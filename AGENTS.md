# Repository instructions

## 会参谋标准流程

- 增加新功能、重构现有功能、修复bug、更新文档，都要落到 `TODO.md` 里的一条 task；
  - 例外：在 `studies` 下添加研究目的的代码时，不需要写入TODO，
- 简单的 task：在 `TODO.md` 里简单写一条即可；
- 复杂的 task：在 `TODO.md` 里写一条 reference（指向计划文档），具体实现细节放到 `docs/plans` 目录下的独立文件；若非常复杂，则放到 `docs/plans` 下的独立目录；
- 当用户说“加个TODO”时，仅将指定的待办事项添加到 `TODO.md` 文件中，不得在当前轮次中实现该TODO;
- 凡涉及代码变更，必须先划分任务；每完成一个任务，必须 commit 一次;
  - 例外：在 `studies` 下添加研究目的的代码时，不需要运行全量测试；
- 每次修改且测试通过后，需检查是否有重构的必要；
- 每次 commit 前：对应模块 ruff/pyright/单测 + `bash scripts/test-smoke.sh`（smoke 本机目标 <20s）；push/PR/发版前运行完整 full integration；nightly 机器暂不启用；
- 例外：若 commit 仅包含文档修改（不涉及代码），则无需运行测试;

## 客户端变更约束

- 若功能涉及客户端变更，不允许直接修改客户端代码；必须把所需的客户端修改写成文档（需求说明：变更点、接口约定、验收标准），由开发者转交给客户端团队/Agent 处理。

## Prod 和官网环境只读约束

- Prod（`10.112.238.232`，`meetingadvisor-admin.nioint.com`）和官网环境（`10.114.64.190`，`meetingadvisor.nioint.com`）均为只读。无论直接在服务器上工作，还是从本地远程访问，都只做诊断，不做修复。
- 不得在两台服务器上修改代码、配置、数据或服务状态，不得安装软件、运行部署脚本、启停或重载服务，也不得在服务器上提交（commit）或推送（push）变更。需要落盘的诊断报告仅在用户明确要求时写入本地工作区。

## Skills

- 在 `.agents/skills` 下加载项目自有的 skills。
