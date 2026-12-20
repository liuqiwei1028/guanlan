"""Import Wind/CSI close levels without ever mixing the former fund proxy."""
from datetime import date
import csv
import io
import math
from pathlib import Path
from threading import Lock
from hashlib import sha256
import os
import shutil

guard = Lock()


def read_mode(folder):
    folder = Path(folder)
    try:
        mode = (folder/'bond-source.txt').read_text(encoding='utf-8').strip()
        if mode in ('cal','core','csv'):
            return mode
    except (OSError, UnicodeError):
        pass
    # Preserve an earlier explicit CSV import on upgrades.
    return 'csv' if (folder/'bond.csv').is_file() else 'cal'


def _save_mode(folder, mode):
    dest = Path(folder)/'bond-source.txt'
    tmp = dest.with_suffix('.tmp')
    try:
        tmp.write_text(mode, encoding='utf-8')
        os.replace(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)


def select_mode(folder, mode):
    if mode not in ('cal','core','csv'):
        raise ValueError('请选择网站标定、原始重建或本地 CSV')
    with guard:
        if mode == 'csv' and not (Path(folder)/'bond.csv').is_file():
            raise ValueError('请先导入 885007.WI 的 CSV 文件')
        _save_mode(folder, mode)
    return dict(mode=mode)


def validate_csv(text, today):
    if not isinstance(text,str) or len(text)>800000 or '\0' in text:
        raise ValueError('文件无效，请选择小于 800 KB 的 UTF-8 CSV')
    rows = csv.reader(io.StringIO(text.lstrip('\ufeff')),strict=True)
    header = [v.strip().upper().removesuffix('.WI').removesuffix('.CSI') for v in next(rows,[])]
    if sorted(header) not in (['885007','DATE'],['885007','DATE','H00300']):
        raise ValueError('首行应为 date,885007 或 date,885007,H00300')
    columns = ['DATE','885007'] + (['H00300'] if 'H00300' in header else [])
    series = {}
    for i, row in enumerate(rows,2):
        if not any(v.strip() for v in row):
            continue
        try:
            if len(row)!=len(header):
                raise ValueError()
            data = dict(zip(header,(s.strip() for s in row)))
            day = date.fromisoformat(data['DATE'])
            if not date(2004,12,31)<=day<=today or day.weekday()>=5:
                raise ValueError()
            values = [float(data[c]) for c in columns[1:]]
            if any(not math.isfinite(v) or v<=0 for v in values):
                raise ValueError()
        except (ValueError,OverflowError):
            raise ValueError(f'第 {i} 行有误，请使用有效交易日、YYYY-MM-DD 日期及正数点位。') from None
        if day in series:
            raise ValueError(f'第 {i} 行的日期重复，请先核对。')
        series[day] = values
    if not series:
        raise ValueError('文件还没有点位记录。')
    buffer = io.StringIO()
    writer = csv.writer(buffer,lineterminator='\n')
    writer.writerow(['date', *columns[1:]])
    for day,values in sorted(series.items()):
        writer.writerow([day.isoformat(), *values])
    return buffer.getvalue(), dict(start=str(min(series)),end=str(max(series)),count=len(series),paired=len(columns)==3)


def import_series(payload, folder, today):
    text,stats = validate_csv(payload.get('csv'),today)
    path=Path(folder)/'bond.csv'
    with guard:
        prev=path.read_bytes() if path.exists() else b''
        fingerprint=sha256(prev).hexdigest()
        if payload.get('preview') is True:
            return dict(stats,token=fingerprint,existing=bool(prev))
        if payload.get('token')!=fingerprint:
            raise ValueError('本地文件已有变化，请重新预览。')
        tmp=path.with_suffix('.tmp')
        try:
            tmp.write_text(text,encoding='utf-8')
            if prev:
                shutil.copyfile(path,path.with_name('bond.previous.csv'))
            os.replace(tmp,path)
            _save_mode(folder,'csv')
        finally:
            tmp.unlink(missing_ok=True)
    return stats
