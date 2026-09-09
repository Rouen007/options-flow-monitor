import zoneinfo
from datetime import datetime, time

NY_TZ = zoneinfo.ZoneInfo("America/New_York")

def is_market_monitoring_time(force_run: bool = False) -> tuple[bool, str]:
    """
    检查当前是否处于美股监控窗口期：
    常规开盘时间：美东时间 09:30 - 16:00 (周一至周五)
    监控时间窗口：盘前 5 分钟 (09:25) 至 盘后 15 分钟 (16:15)
    
    返回：(是否应拉取监控, 状态描述字符串)
    """
    if force_run:
        return True, "强制运行"

    now_ny = datetime.now(NY_TZ)
    weekday = now_ny.weekday() # 0-4 周一至周五, 5-6 周末

    if weekday >= 5:
        return False, "休市中 (周末)"

    cur_time = now_ny.time()
    # 监控窗口：09:25:00 - 16:15:00
    start_window = time(9, 25, 0)
    end_window = time(16, 15, 0)

    if start_window <= cur_time <= end_window:
        if cur_time < time(9, 30, 0):
            return True, "盘前准备 (09:25-09:30)"
        elif cur_time <= time(16, 0, 0):
            return True, "交易进行中 (美东)"
        else:
            return True, "盘后整理 (16:00-16:15)"
    else:
        return False, f"非交易时段 ({now_ny.strftime('%H:%M')} EDT)"

def get_market_status_text() -> str:
    now_ny = datetime.now(NY_TZ)
    is_active, desc = is_market_monitoring_time()
    return f"{desc} | 美东 {now_ny.strftime('%H:%M')}"
