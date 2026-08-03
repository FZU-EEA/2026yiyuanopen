# 当前完整备份

备份时间：2026-08-04 02:14（Asia/Taipei）

## 目录内容

- `board_files_20260804_021505/`：通过 COM17 从开发板实际读取的全部文件，共 25 个文件、3 个目录；`_manifest.txt` 中记录 `errors=0`。
- `local_snapshot/starter/`：当前完整上板代码，包括 `easy_api.py`、配置、算法模块和板载功能模块。
- `local_snapshot/easy_api_main_builder.html`：当前 Scratch 风格代码生成器。
- `local_snapshot/*.md`：Easy API 接口、零基础指南、函数开发指南、使用说明、当前完成情况等文档。
- `local_snapshot/tools/`：REPL 烧录、备份和验证工具。
- `local_snapshot/host_tests/`：Easy API 主机测试。
- `local_snapshot/judge/hard_10_round2/`：第二轮 10 道高难题的配置 HTML、生成代码、截图、操作日志、恢复验证和板测日志。
- `local_snapshot/AGENTS.md` 与 `复杂程序设计实际工作流_CN.md`：工作区开发规范和复杂程序设计流程。

备份共 200 个文件，总大小 12,398,505 字节。

## 关键校验

- 板上 `main.py` 与 `hard_10_round2/q10/main.py`：`A82E4301F363F33C5E61324D254E6EA5CDB3F2F10639117B5CE5C559304DF1FD`
- 板上 `easy_api.py` 与本地 `starter/easy_api.py`：`44694B92EE6E305364944AD2564D9CA604F36497B757F8B8B7833EB2988B7028`
- `easy_api_main_builder.html`：`17BE213F04F7CF794EF2FAC0C1385B9986B3F0FE1BB7105672C175694DCC31E5`

以上哈希均为 SHA-256。板上与本地对应文件一致。
