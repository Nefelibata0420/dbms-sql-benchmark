"""后台压力任务的生命周期控制。"""

from dbslowgen.contracts.actor import Actor
from dbslowgen.contracts.env import EnvSpec
from dbslowgen.m3_execution.actors import ActorReport, ActorRunner, CompositeActorRunner, NoopActorRunner


class BackgroundController:
    """统一管理 CPU、IO 和持锁会话 Actor。

    不传入环境时保持离线行为。传入 EnvSpec 后自动使用真实 Actor Runner。
    """

    def __init__(self, runner: ActorRunner | None = None, env: EnvSpec | None = None):
        if runner is not None:
            self.runner = runner
        elif env is not None:
            self.runner = CompositeActorRunner(env)
        else:
            self.runner = NoopActorRunner()

    def start_all(self, actors: list[Actor]) -> list[ActorReport]:
        return [self.runner.start(actor) for actor in actors]

    def stop_all(self, actors: list[Actor]) -> list[ActorReport]:
        return [self.runner.stop(actor) for actor in actors]

