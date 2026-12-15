"""An owned Seller Centre tab in the existing C-store browser window."""
import json
import subprocess
import time
from pathlib import Path
from importlib.util import module_from_spec, spec_from_file_location

from seller import HOST, IDENTITY

_spec = spec_from_file_location('promotion_shop_bridge', Path(__file__).resolve().parent / 'gmv_analytics/ads.py')
_bridge = module_from_spec(_spec)
_spec.loader.exec_module(_bridge)
J = json.dumps


def osa(expr):
    result = subprocess.run(['osascript', '-l', 'JavaScript', '-'], text=True,
                            input=_bridge.pid_jxa(expr), capture_output=True, timeout=45)
    if result.returncode:
        raise ValueError(result.stderr.strip()[-450:])
    return result.stdout.strip()


class ShopTab:
    def __init__(self, path):
        self.path = path
        self.same = '(location.pathname===new URL('+J(HOST+path)+').pathname && [...new URL('+J(HOST+path)+').searchParams].every(([k,v])=>new URLSearchParams(location.search).get(k)===v))'
        self.ids = osa('JSON.stringify(openStorePage(' + J(HOST + path) + ').ids)')

    def raw(self, expression):
        raw = osa('storePage(' + self.ids + ').js(' + J('JSON.stringify(' + expression + ')') + ')')
        return json.loads(raw) if raw else None

    def js(self, body):
        payload = self.raw('(()=>{if(!(' + IDENTITY + ') || !' + self.same + ')return {error:"页面或 C 店账号已变化"};try{return {value:(()=>{' +
                           body + '})()}}catch(e){return {error:String(e.message)}}})()')
        if payload is None or payload.get('error'):
            raise ValueError((payload or {}).get('error', '无法读取 C 店页面'))
        return payload.get('value')

    def ready(self):
        self.wait_raw('Boolean(' + IDENTITY + ' && ' + self.same + ')',
                      '未能确认 C 店账号或目标页面')

    def wait_raw(self, expr, message, seconds=18):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            value = self.raw(expr)
            if value:
                return value
            time.sleep(.35)
        raise ValueError(message)

    def wait(self, body, message, seconds=18):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            value = self.js(body)
            if value:
                return value
            time.sleep(.35)
        raise ValueError(message)

    def __enter__(self):
        try:
            self.ready()
        except Exception:
            self.close()
            raise
        return self

    def close(self):
        osa('storePage(' + self.ids + ').close()')

    def __exit__(self, *args):
        self.close()
