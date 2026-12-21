# 复现脚本

- `bootstrap.ps1 -Build` 构建 sender 框架镜像。
- `bootstrap.ps1 -Up` 构建并启动 Compose 服务。
- `doctor.ps1` 检查镜像入口、六种机理配置和 smoke 场景。

正式实验前需要在固定容器规格下完成 IO 竞争参数标定。
