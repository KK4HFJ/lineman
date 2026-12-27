# Changelog

## 0.1.1

- A status bar at the bottom of every page: what is being scanned, a progress bar, the time so far, and Stop. When it ends, it says what was found and takes you there.
- The networks list keeps each scan's result in its Progress column, so a quick scan still shows.
- **Scan selected** says so when no network is selected, and needs no selection when there is only one.
- The Map page shows why a router couldn't be read without a click.

## 0.1.0

First version.

- Networks list with names, VLANs, and groups. Import from CSV or a pasted list, and export.
- Scans by ping, TCP, and ARP together, with repeats for devices that miss a packet.
- What is behind each open port: page titles, login banners, and certificates.
- What changed between scans.
- Routers and switches by SNMP v1 and v2c: MAC addresses across routers, switch ports, and a map from LLDP and CDP.
- Tools: "Can't reach it?", ping, trace route, ports, DNS, RDAP and WHOIS, subnet calculator, SNMP, Wake-on-LAN.
- MCP server for Claude desktop, Claude Code, and n8n, limited to the networks you tick.
