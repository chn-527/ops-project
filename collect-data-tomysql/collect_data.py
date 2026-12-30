 # -*- coding=utf-8 -*-
import psutil
import json


def get_data():
    # 内存信息
    memory=psutil.virtual_memory()
    mem_percent=memory.percent

    # 磁盘信息   psutil.disk_partitions()结果是列表，列表中是一个个元组，每个元组代表一个磁盘分区  [ (),(),()]
    disk_info=[]
    for part in psutil.disk_partitions():
        device=part.device
        mountpoint=part.mountpoint
        disk_percent=psutil.disk_usage(mountpoint).percent
        disk_info.append({'device':device,'mountpoint':mountpoint,'disk_percent':disk_percent})
        # 例：disk_info=[{"device": "/dev/mapper/centos-root","mountpoint": "\","disk_percent": 42.3},{},{}]

    # CPU平均负载
    cpu_loadavg=psutil.getloadavg()[1]/psutil.cpu_count()

    return {'mem_percent':mem_percent,'disk_info':disk_info,'cpu_loadavg':cpu_loadavg}

data=get_data()  #data是字典
print(json.dumps(data))  #将data转成字符串进行输出