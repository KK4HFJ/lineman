<img src="lineman/assets/icon.svg" width="96" alt="">

# Lineman

**Network scanner and toolkit you can ask questions. For Windows, Mac, and Linux.**

Lineman finds what is on your networks, remembers it, and tells you what changed. It keeps dozens of subnets and VLANs in one list, draws how your switches connect, and has the everyday tools next to each other. Connect Claude and ask in plain words.

![The devices on one network, with one selected](docs/devices.png)

> **Status:** version 0.1. The scanner is tested with real packets on Linux. It has scanned one small real network on Windows 11. The Mac part is untested.

## Install

Needs Python 3.10 or newer. Download this repository, extract it, and open a terminal in that folder.

**Windows (PowerShell)**

    py -m venv .venv
    .venv\Scripts\pip install .
    .venv\Scripts\lineman

**Linux and Mac**

    python3 -m venv .venv
    .venv/bin/pip install .
    .venv/bin/lineman

On Debian, Ubuntu, or Raspberry Pi OS, `sudo apt install python3-venv libxcb-cursor0` first. It needs no administrator rights to run, and no Nmap or packet driver.

## Using it

1. **Networks:** the network you are on is there already. Add more, or import them all from CSV.
2. Select one or more and choose **Scan selected**. A /24 takes about 10 to 30 seconds, and three run at a time. The log at the bottom shows what is happening, on any page.
3. Double-click a network to see its **Devices**. Right-click a device for ping, trace, all ports, SNMP, Wake-on-LAN, or its web page.
4. After a second scan, **What changed** lists new devices, quiet ones, and ports that opened or closed.

**CSV headings:** `network, name, vlan, group, note`. Also understood: subnet, cidr, mask, vlan id, site, location, description. Pasted lines such as `10.1.20.0/24 VLAN 20 Cameras` work too.

**Ranges** you can type on the Devices page: `192.168.1.0/24`, `192.168.1.10-50`, `10.1.1.250-10.1.2.20`, `192.168.1.*`, or several with commas. Up to 4,096 addresses at a time.

### What the answers mean

- **Missed 1** means the device didn't answer the last scan. It isn't proof that it's off: Wi-Fi devices sleep and lose packets. Several misses in a row mean more.
- **Likely kind** is a guess. Hover over it for the reason.
- **Orange ports** have something worth knowing, such as Telnet or a certificate about to expire. Hover, or select the device.
- **Private address** as the maker: the device made up its MAC, as phones do on Wi-Fi. It can change, and then it looks like a new device.
- Lineman never sends anything to printer ports or to industrial controller ports such as Modbus. It only notes that they're open.

## Routers, switches, and the map

MAC addresses stop at a router. Add your routers and switches on the **Map** page, with a **read-only** SNMP community (v1 or v2c), and Lineman reads:

- the router's ARP table, which gives MAC addresses and makers for devices on routed subnets
- LLDP and CDP neighbors, which draw the map
- each switch's MAC table, which tells the port a device is plugged in to

![A map of a router, switches, and access points](docs/map.png)

It only reads, and never changes a setting. The community name is kept in your computer's own password store. SNMP v1 and v2c send it unencrypted, so use a read-only name and limit which computers may ask. SNMP v3 isn't supported yet.

## Asking Claude

The **Claude** page shows what to paste for Claude desktop, Claude Code, or n8n. Then ask, for example:

- What changed on my networks today?
- Which subnet has the shipping label printer, and which switch port is it on?
- Scan VLAN 20 and tell me if anything looks wrong.
- Why can't I reach 10.1.20.5 on port 443?
- Which devices still have Telnet open?

**What it may do**

| | |
|---|---|
| Look at past scans, the map, and changes | Always |
| Scan, or send Wake-on-LAN | Only on networks you tick in the Networks list |
| Read a router over SNMP | Only ones you added, or on ticked networks |
| Ping, trace, DNS, who owns it, or check one port | Any address |
| Add a network, tick one, or see a community name | Never |
| Name a device or add a note | Yes |

Claude's calls are listed on the Claude page and kept in `~/.lineman/ai-log.jsonl`. With Claude, your device names, addresses, and scan results go to Anthropic as part of the chat. Check your employer's rules first if these are work networks.

## Without a window

For a server or a Raspberry Pi: `lineman-cli --help`. For example:

    lineman-cli import networks.csv
    lineman-cli scan "VLAN 20"
    lineman-cli changes
    lineman-cli allow "VLAN 20"
    lineman-cli serve --address 10.1.0.5

`serve` offers the MCP tools over HTTP for n8n, with a token. It isn't encrypted, so keep it to a trusted network or a tunnel.

## Good to know

- Scan only networks you run or have permission to scan. Security systems may raise an alarm, so tell whoever watches them.
- Everything is stored in `~/.lineman` on your computer. Each copy of Lineman has its own. Export the networks list to share it.
- A network is remembered by its address range, so two sites that use the same range can't be kept apart yet.
- IPv4 and TCP ports only. UDP services aren't scanned, apart from SNMP.
- From behind a VPN or a firewall that answers for everyone, results can be wrong. Lineman says so when it notices.

## License

MIT. The list of makers is IEEE's registry by way of [oui-data](https://github.com/silverwind/oui-data), BSD-2-Clause.
