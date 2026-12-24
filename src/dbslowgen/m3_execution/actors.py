"""M3 异常注入 Actor 的可插拔运行器。

每个 PostgreSQL Actor 都使用独立连接。CPU Actor 使用独立进程，避免
Python 线程的 GIL 让 CPU 压力只停留在发送端进程内部。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from multiprocessing import Event as ProcessEvent
from multiprocessing import Process
from subprocess import Popen
from threading import Event, Lock, Thread
from time import monotonic
from typing import Protocol

import psycopg

from dbslowgen.contracts.actor import Actor, ActorKind
from dbslowgen.contracts.env import EnvSpec


@dataclass
class ActorReport:
    """一个 Actor 生命周期操作的可审计结果。"""

    actor_id: str
    started: bool
    stopped: bool = False
    status: str = "created"
    kind: str | None = None
    worker_count: int = 0
    pids: list[int] = field(default_factory=list)
    connection_count: int = 0
    notes: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


class ActorRunner(Protocol):
    def start(self, actor: Actor) -> ActorReport:
        ...

    def stop(self, actor: Actor) -> ActorReport:
        ...


class NoopActorRunner:
    """离线骨架运行器，供 dry-run 和不连接外部资源的测试使用。"""

    def start(self, actor: Actor) -> ActorReport:
        return ActorReport(
            actor.actor_id,
            started=False,
            status="skipped",
            kind=actor.kind.value,
            notes=["TODO: 未连接真实数据库或操作系统压力源"],
        )

    def stop(self, actor: Actor) -> ActorReport:
        return ActorReport(
            actor.actor_id,
            started=False,
            stopped=True,
            status="skipped",
            kind=actor.kind.value,
            notes=["TODO: 未执行真实清理"],
        )


@dataclass
class _ThreadHandle:
    stop_event: Event
    threads: list[Thread] = field(default_factory=list)
    ready: Event = field(default_factory=Event)
    errors: list[str] = field(default_factory=list)
    connections: int = 0


@dataclass
class _ProcessHandle:
    stop_event: ProcessEvent
    processes: list[Process] = field(default_factory=list)


def _cpu_worker(stop_event: ProcessEvent, duty_cycle: float) -> None:
    """在独立进程中执行可控的 CPU busy/idle 循环。"""

    duty = min(1.0, max(0.0, duty_cycle))
    while not stop_event.is_set():
        busy_until = monotonic() + (0.02 * duty)
        value = 0
        while monotonic() < busy_until:
            value = (value * 33 + 17) % 1000003
        if duty < 1.0:
            stop_event.wait(0.02 * (1.0 - duty))
        if value == -1:
            break


class ProcessActorRunner:
    """运行 CPU_WORKER 和 SUBPROCESS Actor。"""

    def __init__(self, stop_timeout: float = 5.0):
        self.stop_timeout = stop_timeout
        self._handles: dict[str, _ProcessHandle | Popen[str]] = {}
        self._lock = Lock()

    def start(self, actor: Actor) -> ActorReport:
        if actor.kind == ActorKind.CPU_WORKER:
            stop_event = ProcessEvent()
            processes = [
                Process(target=_cpu_worker, args=(stop_event, actor.duty_cycle), daemon=True)
                for _ in range(max(1, actor.n_workers))
            ]
            for process in processes:
                process.start()
            with self._lock:
                self._handles[actor.actor_id] = _ProcessHandle(stop_event, processes)
            return ActorReport(
                actor.actor_id,
                started=True,
                status="running",
                kind=actor.kind.value,
                worker_count=len(processes),
                pids=[process.pid for process in processes if process.pid is not None],
                notes=["CPU worker 已在独立进程中启动"],
            )

        if actor.kind == ActorKind.SUBPROCESS:
            if not actor.command:
                return ActorReport(
                    actor.actor_id,
                    started=False,
                    status="failed",
                    kind=actor.kind.value,
                    errors=["SUBPROCESS Actor 缺少 command"],
                )
            process = Popen(actor.command, text=True)
            with self._lock:
                self._handles[actor.actor_id] = process
            return ActorReport(
                actor.actor_id,
                started=True,
                status="running",
                kind=actor.kind.value,
                worker_count=1,
                pids=[process.pid],
            )

        return ActorReport(
            actor.actor_id,
            started=False,
            status="unsupported",
            kind=actor.kind.value,
            errors=[f"ProcessActorRunner 不支持 {actor.kind.value}"],
        )

    def stop(self, actor: Actor) -> ActorReport:
        with self._lock:
            handle = self._handles.pop(actor.actor_id, None)
        if handle is None:
            return ActorReport(
                actor.actor_id,
                started=False,
                stopped=True,
                status="absent",
                kind=actor.kind.value,
            )
        if isinstance(handle, Popen):
            handle.terminate()
            try:
                handle.wait(timeout=self.stop_timeout)
            except TimeoutError:
                handle.kill()
                handle.wait(timeout=self.stop_timeout)
            return ActorReport(
                actor.actor_id,
                started=True,
                stopped=True,
                status="stopped",
                kind=actor.kind.value,
                pids=[handle.pid],
            )
        handle.stop_event.set()
        for process in handle.processes:
            process.join(timeout=self.stop_timeout)
            if process.is_alive():
                process.terminate()
                process.join(timeout=self.stop_timeout)
        return ActorReport(
            actor.actor_id,
            started=True,
            stopped=True,
            status="stopped",
            kind=actor.kind.value,
            worker_count=len(handle.processes),
            pids=[process.pid for process in handle.processes if process.pid is not None],
        )


class PostgresActorRunner:
    """运行 SQL_SESSION 和 IO_WORKER Actor。"""

    def __init__(self, env: EnvSpec, connect_timeout: float = 5.0, stop_timeout: float = 5.0):
        self.env = env
        self.connect_timeout = connect_timeout
        self.stop_timeout = stop_timeout
        self._handles: dict[str, _ThreadHandle] = {}
        self._lock = Lock()

    def _connect(self) -> psycopg.Connection:
        return psycopg.connect(
            host=self.env.host,
            port=self.env.port,
            dbname=self.env.dbname,
            user=self.env.user,
            password=self.env.password,
            connect_timeout=self.connect_timeout,
        )

    def start(self, actor: Actor) -> ActorReport:
        if actor.kind not in {ActorKind.SQL_SESSION, ActorKind.IO_WORKER}:
            return ActorReport(
                actor.actor_id,
                started=False,
                status="unsupported",
                kind=actor.kind.value,
                errors=[f"PostgresActorRunner 不支持 {actor.kind.value}"],
            )
        handle = _ThreadHandle(stop_event=Event())
        worker_count = 1 if actor.kind == ActorKind.SQL_SESSION else max(1, actor.n_workers)
        for worker_index in range(worker_count):
            target = self._sql_session_loop if actor.kind == ActorKind.SQL_SESSION else self._io_worker_loop
            thread = Thread(
                target=target,
                args=(actor, handle, worker_index),
                name=f"dbslowgen-{actor.actor_id}-{worker_index}",
                daemon=True,
            )
            handle.threads.append(thread)
            thread.start()
        with self._lock:
            self._handles[actor.actor_id] = handle
        ready = handle.ready.wait(timeout=self.connect_timeout + 1.0)
        if not ready:
            return ActorReport(
                actor.actor_id,
                started=False,
                status="timeout",
                kind=actor.kind.value,
                worker_count=worker_count,
                connection_count=handle.connections,
                errors=["Actor 在连接超时时间内未就绪"],
            )
        return ActorReport(
            actor.actor_id,
            started=not bool(handle.errors),
            status="running" if not handle.errors else "degraded",
            kind=actor.kind.value,
            worker_count=worker_count,
            connection_count=handle.connections,
            errors=list(handle.errors),
            notes=["PostgreSQL Actor 已启动独立连接"],
        )

    def _sql_session_loop(self, actor: Actor, handle: _ThreadHandle, _worker_index: int) -> None:
        connection: psycopg.Connection | None = None
        try:
            connection = self._connect()
            with self._lock:
                handle.connections += 1
            with connection.cursor() as cursor:
                for statement in actor.statements:
                    cursor.execute(statement)
                    if cursor.description:
                        cursor.fetchall()
            # 只有完成全部 Actor SQL 后才允许目标事务开始。
            handle.ready.set()
            deadline = monotonic() + max(0, actor.hold_ms) / 1000.0
            while not handle.stop_event.is_set() and monotonic() < deadline:
                handle.stop_event.wait(min(0.1, max(0.0, deadline - monotonic())))
            if actor.release_sql:
                with connection.cursor() as cursor:
                    cursor.execute(actor.release_sql)
            connection.commit()
        except Exception as exc:
            handle.errors.append(str(exc))
            handle.ready.set()
            if connection is not None:
                connection.rollback()
        finally:
            if connection is not None and not connection.closed:
                connection.close()

    def _io_worker_loop(self, actor: Actor, handle: _ThreadHandle, _worker_index: int) -> None:
        connection: psycopg.Connection | None = None
        try:
            connection = self._connect()
            with self._lock:
                handle.connections += 1
            handle.ready.set()
            duty = min(1.0, max(0.0, actor.duty_cycle))
            while not handle.stop_event.is_set():
                cycle_started = monotonic()
                with connection.cursor() as cursor:
                    for statement in actor.statements:
                        cursor.execute(statement.replace("__DBSLOWGEN_WORKER_INDEX__", str(_worker_index)))
                        if cursor.description:
                            cursor.fetchall()
                connection.commit()
                active_time = max(0.001, monotonic() - cycle_started)
                if duty < 1.0:
                    handle.stop_event.wait(active_time * (1.0 - duty) / duty)
        except Exception as exc:
            handle.errors.append(str(exc))
            handle.ready.set()
        finally:
            if connection is not None:
                try:
                    connection.rollback()
                except Exception:
                    pass
                if not connection.closed:
                    connection.close()

    def stop(self, actor: Actor) -> ActorReport:
        with self._lock:
            handle = self._handles.pop(actor.actor_id, None)
        if handle is None:
            return ActorReport(
                actor.actor_id,
                started=False,
                stopped=True,
                status="absent",
                kind=actor.kind.value,
            )
        handle.stop_event.set()
        for thread in handle.threads:
            thread.join(timeout=self.stop_timeout)
        alive = [thread.name for thread in handle.threads if thread.is_alive()]
        errors = list(handle.errors)
        if alive:
            errors.append("仍在运行的 Actor 线程: " + ", ".join(alive))
        return ActorReport(
            actor.actor_id,
            started=bool(handle.threads),
            stopped=not alive,
            status="stopped" if not alive else "cleanup_timeout",
            kind=actor.kind.value,
            worker_count=len(handle.threads),
            connection_count=handle.connections,
            errors=errors,
        )


class CompositeActorRunner:
    """按 Actor 类型把压力源路由到进程或 PostgreSQL 运行器。"""

    def __init__(self, env: EnvSpec, stop_timeout: float = 5.0):
        self.process_runner = ProcessActorRunner(stop_timeout=stop_timeout)
        self.postgres_runner = PostgresActorRunner(env, stop_timeout=stop_timeout)

    def _runner(self, actor: Actor) -> ActorRunner:
        if actor.kind in {ActorKind.CPU_WORKER, ActorKind.SUBPROCESS}:
            return self.process_runner
        return self.postgres_runner

    def start(self, actor: Actor) -> ActorReport:
        return self._runner(actor).start(actor)

    def stop(self, actor: Actor) -> ActorReport:
        return self._runner(actor).stop(actor)

