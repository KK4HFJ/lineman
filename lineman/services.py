"""What a port usually is, what is worth knowing about it, and who makes a device."""
import functools
import gzip
import re
from pathlib import Path

# port: (short name, what it is in plain words)
KNOWN = {
    21: ("FTP", "file transfer"), 22: ("SSH", "secure remote login"), 23: ("Telnet", "remote login without encryption"),
    25: ("SMTP", "mail server"), 53: ("DNS", "name lookups"), 80: ("HTTP", "web page"), 81: ("HTTP", "web page"),
    88: ("Kerberos", "Windows domain login"), 102: ("S7", "Siemens controller"), 110: ("POP3", "mailbox"),
    111: ("RPC", "Unix service list"), 135: ("RPC", "Windows service list"), 139: ("NetBIOS", "older Windows file sharing"),
    143: ("IMAP", "mailbox"), 389: ("LDAP", "directory"), 443: ("HTTPS", "secure web page"),
    445: ("SMB", "Windows file sharing"), 465: ("SMTPS", "mail server"), 502: ("Modbus", "industrial controller"),
    515: ("LPD", "printer"), 548: ("AFP", "older Mac file sharing"), 554: ("RTSP", "camera or video stream"),
    587: ("SMTP", "sending mail"), 631: ("IPP", "printer"), 636: ("LDAPS", "secure directory"), 853: ("DNS over TLS", "secure name lookups"),
    873: ("rsync", "file copy"), 993: ("IMAPS", "secure mailbox"), 995: ("POP3S", "secure mailbox"),
    1433: ("SQL Server", "database"), 1521: ("Oracle", "database"), 1880: ("Node-RED", "automation editor"),
    1883: ("MQTT", "message broker"), 2049: ("NFS", "Unix file sharing"), 2323: ("Telnet", "remote login without encryption"),
    2375: ("Docker", "Docker control without a login"), 2376: ("Docker", "Docker control over TLS"),
    3000: ("HTTP", "web page, often Grafana"), 3128: ("Proxy", "web proxy"), 3306: ("MySQL", "database"),
    3389: ("RDP", "Windows remote desktop"), 4840: ("OPC UA", "industrial data"), 5000: ("HTTP", "web page, often a NAS or an app"),
    5001: ("HTTPS", "web page, often a NAS"), 5060: ("SIP", "phone calls"), 5061: ("SIPS", "phone calls"),
    5357: ("WSD", "Windows device discovery"), 5432: ("PostgreSQL", "database"), 5555: ("ADB", "Android debugging"),
    5672: ("AMQP", "message queue"), 5678: ("HTTP", "web page, often n8n"), 5900: ("VNC", "screen sharing"),
    5985: ("WinRM", "Windows remote management"), 5986: ("WinRM", "Windows remote management"),
    6053: ("ESPHome", "ESPHome device"), 6379: ("Redis", "database"), 6443: ("Kubernetes", "cluster control"),
    7547: ("TR-069", "remote control by an internet provider"), 8000: ("HTTP", "web page"), 8006: ("HTTPS", "web page, often Proxmox"),
    8008: ("HTTP", "web page, often a Chromecast"), 8009: ("Cast", "Chromecast"), 8080: ("HTTP", "web page"),
    8081: ("HTTP", "web page"), 8086: ("InfluxDB", "database"), 8088: ("HTTP", "web page"),
    8123: ("HTTP", "web page, often Home Assistant"), 8266: ("ESP OTA", "ESP8266 updates"), 8291: ("Winbox", "MikroTik router"),
    8443: ("HTTPS", "secure web page"), 8554: ("RTSP", "camera or video stream"), 8883: ("MQTTS", "secure message broker"),
    8888: ("HTTP", "web page"), 9000: ("HTTP", "web page, often Portainer"), 9001: ("HTTP", "web page or MQTT websockets"),
    9090: ("HTTP", "web page, often Prometheus or Cockpit"), 9100: ("JetDirect", "printer"),
    9200: ("Elasticsearch", "database"), 9443: ("HTTPS", "secure web page"), 10000: ("HTTPS", "web page, often Webmin"),
    11211: ("Memcached", "database"), 27017: ("MongoDB", "database"), 32400: ("Plex", "media server"),
    47808: ("BACnet", "building controls"), 62078: ("iPhone sync", "iPhone or iPad"),
}
COMMON = sorted(KNOWN)
QUICK = [21, 22, 23, 53, 80, 139, 443, 445, 554, 631, 1883, 3389, 5900, 8080, 8443, 9100]

# Nothing is ever sent to these. A printer prints whatever arrives, and controllers can stumble over it.
NO_SEND = {102, 502, 515, 4840, 20000, 44818, 47808, *range(9100, 9108)}
TLS = {443, 465, 636, 853, 993, 995, 2376, 5001, 5061, 5986, 6443, 8006, 8443, 8883, 9443, 10000}
WEB = {80, 81, 443, 631, 1880, 2375, 3000, 3128, 5000, 5001, 5357, 5678, 5985, 6443, 8000, 8006, 8008, 8080, 8081, 8086, 8088, 8123,
       8443, 8888, 9000, 9001, 9090, 9200, 9443, 10000, 32400}

WORTH_KNOWING = {
    21: "FTP sends passwords unencrypted.",
    23: "Telnet sends everything, passwords included, unencrypted.",
    2323: "Telnet sends everything, passwords included, unencrypted.",
    2375: "Docker's control port on 2375 usually has no login. Anyone who reaches it can take over that computer.",
    5555: "Android debugging is open. Anyone who reaches it may be able to control the device.",
    7547: "TR-069 lets an internet provider manage the router. It shouldn't be needed from inside your network.",
}
NEEDS_LOGIN = {6379: "Redis", 9200: "Elasticsearch", 11211: "Memcached", 27017: "MongoDB"}


def name(port):
    return KNOWN.get(port, ("unknown", ""))[0]


def meaning(port):
    return KNOWN.get(port, ("", "not a port I know"))[1]


def notes(ports):
    """Plain facts about open ports. `ports` is {port: {...probe results}}."""
    out = [WORTH_KNOWING[p] for p in sorted(ports) if p in WORTH_KNOWING]
    out += [f"{NEEDS_LOGIN[p]} (port {p}) is reachable from the network. Many setups have no password, so check that yours does."
            for p in sorted(ports) if p in NEEDS_LOGIN]
    for p, r in sorted(ports.items()):
        days = (r.get("tls") or {}).get("days_left")
        if days is not None and days < 0:
            out.append(f"The certificate on port {p} expired {-days} day{'s' * (days != -1)} ago.")
        elif days is not None and days < 21:
            out.append(f"The certificate on port {p} expires in {days} day{'s' * (days != 1)}.")
    return out


PHONES = [                                                # phones hide their maker on Wi-Fi, but most give their name away
    (r"ipad", "iPad"), (r"iphone", "iPhone"), (r"galaxy-?tab|\bsm-[tx]\d{3}", "Samsung tablet (Android)"),
    (r"galaxy|\bsm-[agsnf]\d{3}|\bs2\d-?(ultra|plus|fe)\b|(-s-)(s2\d|a\d\d|z-?(fold|flip)-?\d|note-?\d\d)\b", "Samsung phone (Android)"),
    (r"\bpixel-?\d", "Google phone (Android)"), (r"oneplus|redmi|xiaomi|^android", "Android phone or tablet")]


def guess(maker, ports, name, mac):
    """A likely kind of device and the reason, or ("", ""). A guess, and always shown as one.
    What the device is comes before what it does: a Raspberry Pi that runs OctoPrint is a Raspberry Pi."""
    m, n = maker.lower(), name.lower()
    shown = " ".join(f"{r.get('banner', '')} {r.get('title', '')} {r.get('server', '')}" for r in ports.values()).lower()
    phone = next((kind for look, kind in PHONES if re.search(look, n)), "")
    octo = "octoprint" in shown or "octopi" in n
    rules = [
        ("Raspberry Pi" + (" with OctoPrint" if octo else ""), "raspberry" in m or "raspbian" in shown or "raspberrypi" in n,
         "of its maker" if "raspberry" in m else "of its login text or name"),
        ("ESP32 or ESP8266", "espressif" in m or n.startswith(("esp32", "esp-", "esp_", "esp8266")), "of its maker or name"),
        (phone, bool(phone), "of its name"),
        ("iPhone or iPad", 62078 in ports, "it has the iPhone sync port open"),
        ("Printer", 9100 in ports or 515 in ports or (631 in ports and 22 not in ports), "it has a printer port open"),
        ("Camera", 554 in ports or 8554 in ports, "it offers a video stream"),
        ("ESPHome device", 6053 in ports, "it has the ESPHome port open"),
        ("3D printer server", octo, "it says OctoPrint"),
        ("Router or access point", any(w in shown for w in ("openwrt", "luci", "routeros", "unifi", "pfsense", "opnsense", "dropbear"))
         or 8291 in ports, "of what it says on its login or web page"),
        ("Windows computer", 3389 in ports or (135 in ports and 445 in ports), "it has Windows ports open"),
        ("Chromecast or TV", 8009 in ports, "it has the Chromecast port open"),
        ("Linux computer", "ubuntu" in shown or "debian" in shown, "of its login text"),
        ("Phone or laptop", bool(mac) and private_mac(mac) and not ports, "it uses a private Wi-Fi address and has no open ports"),
    ]
    return next(((kind, why) for kind, hit, why in rules if hit), ("", ""))


def private_mac(mac):
    """True for a made-up address, as phones use on Wi-Fi."""
    return bool(mac) and bool(int(mac[:2], 16) & 2)


def maker(mac):
    if not mac:
        return ""
    if private_mac(mac):
        return "Private address"
    digits, table = mac.replace(":", ""), _makers()
    return next((table[digits[:n]] for n in (9, 7, 6) if digits[:n] in table), "")      # small makers share a block, so longest first


@functools.cache
def _makers():
    raw = (Path(__file__).parent / "assets" / "makers.txt.gz").read_bytes()
    return dict(line.split("\t", 1) for line in gzip.decompress(raw).decode().split("\n"))
