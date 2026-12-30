import paramiko
import json
import traceback
import pymysql
from datetime import datetime
from pymysql import Connection as DataBaseConnection

# 1.脚本下发：定义一个类，创建ssh连接-->尝试远程连接-->定义远程执行的方法-->定义下发脚本的方法
# 2.远程执行脚本文件：判断脚本是否已经存在在当前节点-->不存在则下发-->执行脚本-->获取脚本运行的结果，对结果进行处理
# 3.数据检查：哪一项超过阈值90%，就进行示警（红色输出）
# 4.数据入库：向数据库中插入数据，只插入我们需要的五项

# 要下发脚本的名称
script_name="collect_data.py"

# 1.脚本下发:建立ssh连接并定义几个类方法
class Connection():
    def __init__(self,host,port,user,password):
        # 初始化连接
        self.host=host
        self.port=int(port) if port else 22
        self.user=user
        self.password=password
        self.connected=False
 
        self.ssh=None # 先声明，用到的时候再创建。如果不写这一行，当连接失败或还没连接时调用其它类方法，用到self.ssh，但是这个属性根本不存在
        
       
    # 远程连接节点
    def connect(self):
        if self.connected:  # 节点已经连接
            return True
        else:       # 节点还没有连接
            try:
                # 创建一个ssh客户端
                self.ssh=paramiko.SSHClient()
                ssh=self.ssh
                ssh.set_missing_host_key_policy(paramiko.WarningPolicy())
                # 进行连接
                ssh.connect(self.host,self.port,self.user,self.password,timeout=10)
                # 连接成功，修改属性值
                self.connected=True
                return True
            except Exception as e:
                print("远程连接失败，异常：%s" %e)
                return False
        
    # 定义方法，建立通道，远程执行命令
    def run(self,cmd):
        # 建立通道
        channel=self.ssh.get_transport().open_session()
        # 执行命令
        channel.exec_command(cmd)
        #设置超时时间
        channel.settimeout(10)
        # 获取命令执行的结果
        stdout=channel.makefile("r").read()
        stderr=channel.makefile_stderr("r").read()
        code=channel.recv_exit_status()

        return code,stdout,stderr

    # 定义方法，进行文件下发
    def put(self,src_path,dest_path):
        try:
            # 创建sftp对象
            sftp=self.ssh.open_sftp()
            print("在节点%s上进行脚本文件%s的下发。。。" %(self.host,script_name))
            # 进行脚本下发
            sftp.put(src_path,dest_path)
            return True
        except Exception as e:
            print("节点%s上脚本文件%s下发失败，异常：%s" %(self.host,script_name,e))

    # 定义方法，关闭ssh连接
    def close(self):
        if self.ssh:
            self.ssh.close()
        self.connected=False




# 3.数据检查
THRESHOLD=90.0
color_map={'red':31,'green':32,'yellow':33}

# 打印带颜色的内容（示警)
def print_with_color(msg,color):
    c=color_map[color]
    print("\033[%sm%s\033[0m" %(c,msg))


def check_threshold(host,key,val):
    if isinstance(val,(int,float)) and key.endswith("percent") and val>THRESHOLD:
        print_with_color("节点%s上的%s值超过阈值%.2f，值为%.2f" %(host,key,THRESHOLD,val))


def check_data(data):  # data是大字典 { k1:v1,k2:v2,k3:[ {ik1:iv1,ik2:iv2},{},{}],k4:v4 }
    host=data['host']
    for key in data:
        if isinstance(data[key],list):
            for i in range(len(data[key])):
                for inner_key in data[key][i]:
                    check_threshold(host,inner_key,data[key][i][inner_key])
        else:
            check_threshold(host,key,data[key])



# 4.数据入库
def save_to_mysql(data_list):  # data_list是大列表 【 {k1:v1,k2:v2,k3:[ {ik1:iv1,ik2:iv2},{},{}],k4:v4},{},{},{}】
    part_list=[]  # 定义一个列表，存储我们要插入的数据 

    # 实例化类---创建一个对象，连接数据库
    db=DataBaseConnection(host='您的IP',port=3306,user='您的MySQL用户名',password='您的密码',database='您的数据库名')
    # 创建游标
    cursor=db.cursor()
    # 执行命令
    sql="insert into host_info(hostname,mem_percent,disk_info,cpu_loadavg,check_time) values(%s,%s,%s,%s,%s)"
    try:
        for data in data_list:   # data是大字典 { k1:v1,k2:v2,k3:[ {ik1:iv1,ik2:iv2},{},{}],k4:v4 }
            host=data['host']
            mem_percent=data['mem_percent']
            disk_info=json.dumps(data['disk_info'])  #disk_info是一个列表，强转成字典
            cpu_loadavg=data['cpu_loadavg']
            check_time=data['check_time']
            # 注意：append的参数必须是一个元组
            part_list.append((host,mem_percent,disk_info,cpu_loadavg,check_time))

        cursor.executemany(sql,part_list)
        # 提交
        db.commit()
        print_with_color("向数据库中插入数据成功",color='green')
        
    except Exception as e:
        print("执行命令失败，异常：%s" %e)
        db.rollback() # 回滚
    finally:
        db.close()



# 2.远程执行脚本文件
hosts=['center','sp-1','sp-2','sp-3']
port=22
user='root'
password='您的root密码'


data_list=[]  # 定义一个列表，存储每台节点的信息 [ {},{},{},{} ] 
# 依次操作每一台远程节点
for host in hosts:
    conn=Connection(host,port,user,password)
    if not conn.connect():
        print("节点%s连接失败，跳过" %host)
        continue

    # 判断当前节点，脚本是否存在
    res,_,_=conn.run("ls /tmp/{}".format(script_name))

    if res==0:
        print("节点%s上脚本文件%s已经存在" %(host,script_name))
    else:
        # 脚本不存在，下发脚本
        try:
            print("在节点%s上下发脚本%s" %(host,script_name))
            conn.put(script_name,"/tmp/{}".format(script_name))
        except Exception as e:
            print("在节点%s上下发脚本%s失败，异常：%s" %(host,script_name,e))

    # 执行脚本,获取脚本执行的结果
    try:
        cmd="/bin/python3 /tmp/{}".format(script_name)
        code,out,err=conn.run(cmd)
        if code==0: # 脚本执行成功，采集到数据了
            print("在节点%s上执行脚本%s成功" %(host,script_name))
            #获取脚本执行的结果--去掉两端空白之后，转成字典
            collect_data=json.loads(out.strip())
            # 给脚本执行的结果（字典）添加两个值
            collect_data['host']=host
            collect_data['check_time']=datetime.now().strftime("%Y-%m-%d %H:%M:%S")

            # 对脚本执行的结果进行处理
            check_data(collect_data)  # 检查数据

            # 将该节点处理好的的数据添加到data_list中
            data_list.append(collect_data)
    except Exception as e:
        print("在节点%s上执行脚本%s失败，异常：%s" %(host,script_name,e))
    conn.close()


# 四台节点都操作完毕之后，统一入库
save_to_mysql(data_list)
    

