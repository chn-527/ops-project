# 多节点资源采集与入库系统

用 Python 写的小型运维工具：通过 SSH 把采集脚本下发到 4 台 Linux 节点执行，回收内存、磁盘、CPU 负载数据，做阈值检查后统一写入 MariaDB。

代码两个文件，`combat.py` 约 190 行，`collect_data.py` 26 行。

## 1. 解决什么问题

手工巡检的流程是：挨台 SSH 登录 → 敲 `free`、`df`、`uptime` → 看数字 → 记下来。四台机器十几分钟，而且只有一个时间点的快照，想查"昨天磁盘什么时候涨起来的"没有数据。

这个项目把流程变成一条命令：

- 一次采集全部节点
- 数据统一落一张表，可以查历史
- 超过阈值直接标红提示

## 2. 架构

```
        +--------------------------------+
        |  控制端  combat.py              |
        |  1. 建立 SSH 连接               |
        |  2. 检查 /tmp 下脚本是否存在     |
        |  3. 不存在则 SFTP 下发           |
        |  4. 远程执行，回收一行 JSON      |
        |  5. 阈值检查（终端标红）          |
        |  6. 汇总入库 MariaDB            |
        +---------------+----------------+
                        | SSH (paramiko) / SFTP
        +---------------+---------------+
        |               |               |
     center           sp-1            sp-2       sp-3
     每台执行 /tmp/collect_data.py → 输出一行 JSON
```

**采集逻辑跑在被控端，控制端只做调度和汇总。** 两个理由：一是屏蔽发行版差异，`free`/`df` 的输出格式随版本变化，用 Python 拿结构化数据更稳；二是采集开销落在被控端，节点数量增加时控制端压力不变。

## 3. 文件说明

| 文件 | 运行位置 | 职责 |
|---|---|---|
| `combat.py` | 控制端 | 连接管理、脚本下发、远程执行、结果校验、入库 |
| `collect_data.py` | 被控端 | 采集本机内存/磁盘/CPU，输出一行 JSON |

`collect_data.py` 不需要手工分发，`combat.py` 会通过 SFTP 推到被控端的 `/tmp/`。

## 4. 环境（实测配置）

| 项目 | 版本 / 值 |
|---|---|
| 操作系统 | CentOS 7.9 |
| 控制端 Python | pyenv 3.8.9（需 paramiko、pymysql） |
| 被控端 Python | 系统 `/usr/bin/python3` 3.6.8（需 psutil） |
| psutil | 5.6.7 及以上（必须 ≥ 5.6.2，`getloadavg` 从这个版本开始有） |
| 数据库 | MariaDB 5.5.68，端口 3306 |
| 节点 | center(192.168.199.140)、sp-1、sp-2、sp-3 |

### 为什么控制端和被控端用不同 Python

`combat.py` 里远程执行用的是绝对路径：

```python
cmd="/bin/python3 /tmp/{}".format(script_name)
```

`/bin/python3` 指向系统 Python 3.6.8，**不走 pyenv**。控制端自己用 pyenv 的 3.8.9，因为它的 pip 能顺利装上 paramiko。

两套 Python 互不干扰，分工清楚：

- 控制端（`combat.py`）→ pyenv 3.8.9
- 被控端（`collect_data.py`）→ 系统 `/bin/python3`

**不要改成 `cmd="python3 /tmp/..."`。** SSH 远程执行走非交互 shell，不读 `~/.bashrc`，pyenv 的初始化不会执行，`PATH` 里没有 shims，会报 `python3: command not found`——而你在终端里手敲同一条命令却是好的，极难排查。

## 5. 环境准备

### 5.1 四台被控端（含 center）

```bash
yum install -y python3
/usr/bin/python3 -m pip install psutil -i https://pypi.tuna.tsinghua.edu.cn/simple
```

验证：

```bash
/bin/python3 -c "import psutil; print(psutil.__version__, psutil.getloadavg())"
```

三样都要有：版本号、三个浮点数。只 `import` 成功不够，`collect_data.py` 用到了 `getloadavg()`。

**`pip` 必须写成 `/usr/bin/python3 -m pip`**。直接敲 `pip3` 会走 pyenv 的 shim，装到 3.8.9 环境里，系统的 `/bin/python3` 依然 `import` 不到，看起来"装了却没用"。

如果 `yum install python3` 报包不存在，说明系统版本低于 7.7，需要 EPEL：

```bash
yum install -y epel-release
yum install -y python36 python36-psutil
ln -s /usr/bin/python36 /usr/bin/python3
```

### 5.2 控制端

```bash
pyenv global 3.8.9
python3 -m pip install paramiko pymysql -i https://pypi.tuna.tsinghua.edu.cn/simple
```

验证：

```bash
python3 -c "import paramiko, pymysql; print(paramiko.__version__, pymysql.__version__)"
```

**用哪个 python 跑脚本，就把包装进哪个 python。** 命令里必须带 `-m pip`，不能用裸的 `pip3`，否则可能装到另一个解释器里，运行时报 `ModuleNotFoundError`。

## 6. 数据库准备

```sql
CREATE DATABASE IF NOT EXISTS ops DEFAULT CHARSET utf8mb4;

USE ops;

CREATE TABLE host_info (
    id           INT AUTO_INCREMENT PRIMARY KEY,
    hostname     VARCHAR(64) NOT NULL COMMENT '节点别名',
    mem_percent  FLOAT       NOT NULL COMMENT '内存使用率 %',
    disk_info    TEXT        NOT NULL COMMENT '磁盘信息，JSON 字符串',
    cpu_loadavg  FLOAT       NOT NULL COMMENT '5 分钟负载 / 核数',
    check_time   DATETIME    NOT NULL COMMENT '采集时间',
    KEY idx_host_time (hostname, check_time)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='节点资源采集记录';
```

建应用账号：

```sql
CREATE USER 'chn'@'%' IDENTIFIED BY '<DB_PASSWORD>';
GRANT ALL PRIVILEGES ON ops.* TO 'chn'@'%';
FLUSH PRIVILEGES;
```

**`host` 用 `%` 而不是 IP 段。** MariaDB 收到连接会对客户端 IP 做反向解析，解成主机名（比如 `center`），然后拿 `'chn'@'center'` 去匹配授权表。如果授权写的是 `'chn'@'192.168.199.%'`，模式以 IP 开头，匹配不了字符串 `center`，直接 `Access denied`——报错看不出是主机名问题，很容易误判成密码错。

两个解决办法，选一个：

- `'chn'@'%'`：任意主机都行（实验环境够用）
- 配置 `skip-name-resolve` 关掉反向解析，让匹配走 IP

字段名和顺序必须和 `combat.py` 里的 INSERT 语句完全一致，否则 `executemany` 报 `Column count doesn't match` 或 `Unknown column`。

## 7. 配置

`combat.py` 里需要改的地方：

```python
# 第 14 行：下发脚本名，必须和本地文件名一致
script_name="collect_data.py"

# 第 116 行：数据库连接
db=DataBaseConnection(
    host='<DB_HOST>',      # 数据库 IP
    port=3306,             # 默认端口，不要写 22
    user='chn',
    password='<DB_PASSWORD>',
    database='ops'         # 库名
)

# 第 145-148 行：被控端清单和 SSH 凭据
hosts=['center','sp-1','sp-2','sp-3']
port=22
user='root'
password='<SSH_PASSWORD>'
```


## 8. 运行

```bash
cd <combat.py 所在目录>
python3 combat.py
```

**必须在 `combat.py` 和 `collect_data.py` 同一目录下执行**，因为下发用的是相对路径。

首次运行输出：

```
在节点center上下发脚本collect_data.py
在节点center上进行脚本文件collect_data.py的下发。。。
在节点center上执行脚本collect_data.py成功
...
向数据库中插入数据成功
```

第二次运行前几行会变成 `节点center上脚本文件collect_data.py已经存在`，因为 `/tmp` 里已经有了。

### 改了采集脚本怎么办

因为逻辑是"存在就不下发"，本地 `collect_data.py` 改了之后远端不会自动更新。必须手工清掉：

```bash
for h in center sp-1 sp-2 sp-3; do
  ssh root@$h 'rm -f /tmp/collect_data.py'
done
python3 combat.py
```

## 9. 验证

```bash
mysql -h 192.168.199.140 -P 3306 -uchn -p \
  -e "SELECT hostname,mem_percent,cpu_loadavg,check_time FROM ops.host_info;"
```

实测输出：

![脚本运行输出](/images/combat-run.png)

![四台节点入库结果](/images/select-result.png)


四条 `check_time` 完全相同是正常的：时间戳由控制端的 `datetime.now()` 生成，一次循环里四台顺序执行完不到一秒，落在同一秒。

再跑一次，行数从 4 变 8，说明是追加写入而不是覆盖。

### 演示阈值告警

四台都低于 90%，正常情况下看不到红字。想验证告警功能，临时调小阈值：

```bash
cp combat.py combat.py.bak
sed -i 's/^THRESHOLD=90.0/THRESHOLD=20.0/' combat.py
python3 combat.py
```

会输出：

```
节点center上的mem_percent值超过阈值20.00，值为22.10
```

验证完改回去：

```bash
mv combat.py.bak combat.py
```

## 10. 核心实现要点

### 10.1 用 Channel 而不是 `exec_command`

```python
channel=self.ssh.get_transport().open_session()
channel.exec_command(cmd)
channel.settimeout(10)
stdout=channel.makefile("r").read()
stderr=channel.makefile_stderr("r").read()
code=channel.recv_exit_status()
```

- `settimeout(10)` 管的是**通道上的 IO**，10 秒没新数据就抛超时，某台节点网络卡住不会拖死整个程序
- stdout / stderr 分开读，能区分正常输出和报错
- `recv_exit_status()` **必须最后调**，它要等命令真正结束；放在 `read()` 前面会一直阻塞，看起来像假死

### 10.2 脚本存在性用退出码判断

```python
res,_,_=conn.run("ls /tmp/{}".format(script_name))
if res==0:
    print("节点%s上脚本文件%s已经存在" %(host,script_name))
else:
    conn.put(script_name,"/tmp/{}".format(script_name))
```

`ls` 成功返回 0，失败返回非 0，直接当布尔用，比 `test -f` 省事。

### 10.3 批量入库用 `executemany`

```python
cursor.executemany(sql,part_list)
db.commit()
```

四台如果每条都 `execute` + `commit`，就是四次往返、四次事务。攒成一个列表一次提交，网络开销降到 1/4，而且要么全成功要么全回滚，不会出现"三台进了、一台没进"。

异常分支里 `db.rollback()` 必须有，`finally: db.close()` 保证连接不泄漏。

### 10.4 检查逻辑和具体指标解耦

```python
def check_threshold(host,key,val):
    if isinstance(val,(int,float)) and key.endswith("percent") and val>THRESHOLD:
        print_with_color("节点%s上的%s值超过阈值%.2f，值为%.2f" %(host,key,THRESHOLD,val))
```

两个过滤条件：

- `isinstance(val,(int,float))` 排掉字符串型字段（`host`、`check_time`、`device`、`mountpoint`）
- `key.endswith("percent")` 排掉非百分比指标（`cpu_loadavg`）

剩下能通过的必然是指标型百分比。以后加 `swap_percent`，遍历代码一行不用改。

磁盘信息是"列表套字典"，比内存、CPU 深一层，用 `isinstance(data[key],list)` 判断要不要再钻一层。

### 10.5 阈值告警用 ANSI 转义码

```python
color_map={'red':31,'green':32,'yellow':33}
print("\033[%sm%s\033[0m" %(c,msg))
```

红=超阈值，绿=入库成功，黄=没采到数据。

## 11. 踩过的坑

| 现象 | 原因 | 解决 |
|---|---|---|
| `AttributeError: 'NoneType' has no attribute 'get_transport'` | `__init__` 里只声明 `self.ssh=None`，循环里忘了调 `connect()` | 在 `run()` 前加 `if not conn.connect(): continue` |
| `Authentication failed` | 第 148 行的 SSH 密码不对 | 单独 `ssh root@host` 试一遍 |
| `Access denied for user 'chn'@'center'` | 授权写的是 IP 段，但服务端反向解析成了主机名 | 授权改 `'chn'@'%'`，或配 `skip-name-resolve` |
| `Unknown column 'host' in 'field list'` | INSERT 写的 `host`，表里字段叫 `hostname` | 统一成 `hostname` |
| `Incorrect datetime value: '2026-12-30 151230'` | `strftime("%Y-%m-%d %H%M%S")` 少了两个冒号 | 改成 `"%Y-%m-%d %H:%M:%S"` |
| `JSONDecodeError: Extra data: line 2 column 1` | `collect_data.py` 被粘贴了两遍，打印了两行 JSON | 删掉重复段，`wc -l` 确认只有 26 行 |
| `ModuleNotFoundError: paramiko` | `python3` 是 pyenv shim，包装进了别的解释器 | 用 `python3 -m pip install` 装到同一个解释器 |
| `/bin/python3: 没有那个文件或目录` | 那台没装系统 python3 | `yum install -y python3` |
| `ModuleNotFoundError: psutil` | 被控端缺 psutil | `/usr/bin/python3 -m pip install psutil` |
| pip 装 psutil 报 `failed with error code 1 ... psutil/` | 没有 gcc，从源码编译失败 | 装 `gcc python3-devel`，或锁定 `psutil==5.9.8`（最后支持 3.6 的版本） |
| `TypeError: not enough arguments for format string` | `%s` 有三个但只传了一个参数 | `%(self.host,script_name,e)` |
| 打印"插入数据成功"但库里没数据 | `data_list` 为空时 `executemany` 不报错 | 加 `if len(data_list)>0` 判断 |

## 12. 已知限制

这些是代码当前的真实状态：

| 限制 | 表现 |
|---|---|
| 明文密码 | SSH 与数据库密码都写在源码里，公开仓库前必须改 |
| 直连 root | 用 root + 密码登录，禁用密码登录的环境跑不通 |
| 串行采集 | `for host in hosts` 一台一台来，节点多了耗时会叠加 |
| 异常被吞 | 连接失败或采集失败只 `print` 后继续，结果里看不出哪台漏了 |
| 无前置检查 | 被控端缺 psutil 时报错在中途，不是一开始就发现 |
| 无重试 | 网络抖动一次就漏采一台 |
| 告警不落库 | 超阈值只在终端标红，程序退出后没有痕迹 |
| `disk_info` 存 JSON 字符串 | MariaDB 5.5 没有 JSON 函数，按分区聚合只能靠字符串处理 |
| 目标主机校验宽松 | `WarningPolicy()` 遇到未知主机只警告不断开，防中间人弱于 `RejectPolicy` |

## 13. 可改进方向

1. **配置外置**：`config.toml` + `os.getenv()`，密码不进仓库
2. **并发采集**：`concurrent.futures.ThreadPoolExecutor(max_workers=8)`，SSH 是 IO 密集型，线程足够
3. **前置自检**：采集前先跑 `import psutil` 试探，失败就明确报告"该节点环境不全"
4. **失败清单**：把连接失败的节点收集起来，最后统一打印
5. **告警落库**：新增 `alarm_log` 表，超阈值时写一条
6. **密钥登录**：`paramiko.RSAKey.from_private_key_file()` + `RejectPolicy` + `load_system_host_keys()`
7. **拆表**：`disk_info` 拆成独立的 `disk_status` 表，一行一个分区，普通 SQL 就能聚合
8. **可视化**：数据已经在库里，接 Grafana 出趋势图

## 14. 上传到 GitHub

推之前先脱敏，确认没有真实凭据：

```bash
grep -rn "password\|192.168" *.py
```

命中的换成占位符。**如果这些密码在真实环境用过，改完代码后应立刻修改服务器密码**——一旦进了 Git 历史，即使后续删除，历史提交里仍然能查到。

```bash
git init
git add combat.py collect_data.py README.md .gitignore
git commit -m "初始化：多节点资源采集与入库"
git remote add origin git@github.com:<用户名>/<仓库名>.git
git push -u origin main
```

`.gitignore` 至少包含：

```
__pycache__/
*.pyc
.env
config.toml
```