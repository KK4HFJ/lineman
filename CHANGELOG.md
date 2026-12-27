# Changelog

## 0.1.8

- Installers for Windows and Mac. You don't need Python anymore. On Linux and Raspberry Pi, run it from the source as before.
- The AI page shows full commands for `lineman-cli`, ready to paste, wherever Lineman is installed.
- `lineman --check` tests an installation. It scans only the computer it's on.

If you change from the source to the installer, copy the setup text from the AI page into your AI app again, because the path is new.

## 0.1.7

- Every column in the devices list can be made wider or narrower. The divider after **Open ports** was locked.

## 0.1.6

First public release.

- Lineman works with any AI app that supports MCP, so the page, the tick box, and the log now say "AI" instead of "Claude". The log names the app that asked.
- `lineman-cli ask` puts a question to a model on your own computer, through Ollama. It only reads past scans, unless you add `--live`.

## 0.1.5

- The setup text on the Claude page always has the full path. Started from its own folder on Windows, Lineman could give one that Claude desktop can't find.
- README: how to connect Claude desktop and Claude Code step by step, and what to ask.

## 0.1.4

- A log window on every page takes the place of the status bar. It shows scans, the tools, router readings, and what Claude asks for, as they happen, with the progress bar and Stop on top. Drag its edge to resize it, hide it, clear it, or save it.
- The tools show their progress. Before, a check of all ports gave no sign of life.

## 0.1.3

- MAC addresses are noted the moment a device answers, before anything can clear them from the system's table. On Windows, a sleepy phone could still end up without one.
- More room for the likely kind.

## 0.1.2

- On Windows, a device that answers but loses its ARP reply no longer ends up without a MAC address.
- A current list of makers, with 54,000 entries. Newer ESP32 boards and laptops were missing from the old one.
- Phones and tablets are recognized by name, such as "Samsung phone (Android)".
- A Raspberry Pi is called that whatever it runs, for example "Raspberry Pi with OctoPrint".
- This computer's own system is shown, such as "This computer (Windows 11)".
- The open ports get the spare width in the devices list.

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
