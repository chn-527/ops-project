# ops-project

运维方向的实践项目集合。每个项目一个独立子目录，可单独运行。

## 项目列表

| 项目 | 说明 | 技术栈 |
| --- | --- | --- |
| [collect-data-tomysql](./collect-data-tomysql/) | 多节点资源采集入库，一条命令采完四台机器并落库 | Python / paramiko / psutil / MariaDB |

## 目录约定

- 每个项目一个子目录，目录名用小写英文加连字符
- 项目目录内自带 README，说明环境、用法和注意事项
- 所有项目共用同一套占位符：`<SSH_PASSWORD>`、`<DB_PASSWORD>`、`<DB_HOST>`
