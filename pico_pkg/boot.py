"""
boot.py · Raspberry Pi Pico W
Conecta a la WiFi configurada en secrets.py. Si no hay credenciales
(o falla la conexión), arranca en modo punto de acceso para poder
abrir la web sin depender del router.
"""
import time
import network

try:
    import gc
    gc.collect()
except Exception:
    pass


def _secrets():
    try:
        import secrets
        return secrets
    except ImportError:
        return None


def _start_ap():
    ap = network.WLAN(network.AP_IF)
    ap.active(True)
    try:
        ap.config(ssid="TikCurator", password="tikcurator123")
    except Exception:
        try:
            ap.config(ssid="TikCurator")
        except Exception:
            pass
    print("Modo AP: red 'TikCurator' clave 'tikcurator123'")
    print("Web:     http://%s/" % ap.ifconfig()[0])


def _connect(ssid, password):
    sta = network.WLAN(network.STA_IF)
    sta.active(True)
    try:
        sta.config(pm=0xA11140)  # sin ahorro de energía: menos latencia
    except Exception:
        pass
    sta.connect(ssid, password)

    deadline = time.time() + 25
    while not sta.isconnected() and time.time() < deadline:
        time.sleep(0.5)

    if sta.isconnected():
        ip, mask, gw, dns = sta.ifconfig()
        print("WiFi OK: %s" % ip)
        print("Web:     http://%s/" % ip)
        return True
    print("WiFi: no se pudo conectar a '%s'" % ssid)
    return False


def main():
    s = _secrets()
    ssid = getattr(s, "WIFI_SSID", "") if s else ""
    password = getattr(s, "WIFI_PASS", "") if s else ""

    if ssid and _connect(ssid, password):
        return
    _start_ap()


main()
