<img src="lineman/assets/icon.svg" width="96" alt="">

# Lineman

**Network scanner and toolkit you can ask questions. For Windows, Mac, and Linux.**

Lineman finds what is on your networks, remembers it, and tells you what changed. It keeps dozens of subnets and VLANs in one list, draws how your switches connect, and has the everyday tools next to each other. Connect an AI, such as Claude, and ask in plain words.

![The devices on one network, with one selected](docs/devices.png)

Read the article: [I wanted a network scanner I could ask questions, so I made Lineman](https://kk4hfj.com/blog/lineman-network-scanner-ask-questions?utm_source=github)

> **Status:** version 0.1. The scanner is tested with real packets on Linux. It has scanned one small real network on Windows 11. On a Mac, its tests pass on GitHub's machines, but no person has used it there yet. If you do, please open an issue and say how it went.

## Install

Get the file for your computer from the [Releases page](https://github.com/KK4HFJ/lineman/releases). It includes everything, so you don't need Python, Nmap, or a packet driver.

- **Windows 10 or 11:** `Lineman-…-Windows-Setup.exe`. It installs for you alone and doesn't need an administrator.
- **Mac, macOS 14 or newer:** `Lineman-…-Mac-Apple-Silicon.dmg` for an M1 or newer, `Lineman-…-Mac-Intel.dmg` for an older Mac. Open it and drag Lineman to Applications.
- **Linux and Raspberry Pi:** [run it from the source](#or-run-it-from-the-source).

These files aren't signed yet, so the first start brings a warning. On Windows, choose **More info**, then **Run anyway**. On a Mac, try to open it once, then go to **System Settings**, **Privacy & Security**, and choose **Open Anyway**. A Mac may also ask whether Lineman may find devices on your local network. Without that, it finds nothing.

Antivirus programs and company security software sometimes stop network scanners. On a work computer, ask your administrator first.

Before you update on Windows, close Lineman, quit Claude desktop, and end any Claude Code sessions, or let Setup close them. Your networks and past scans are kept.

## Or run it from the source

Needs Python 3.10 or newer. Download this repository, extract it, and open a terminal in that folder.

**Windows (PowerShell)**

    py -m venv .venv
    .venv\Scripts\pip install .
    .venv\Scripts\lineman

**Linux and Mac**

    python3 -m venv .venv
    .venv/bin/pip install .
    .venv/bin/lineman

On Debian, Ubuntu, or Raspberry Pi OS, `sudo apt install python3-venv libxcb-cursor0` first. It needs no administrator rights to run.

## Using it

1. **Networks:** the network you are on is there already. Add more, or import them all from CSV.
2. Select one or more and choose **Scan selected**. A /24 takes about half a minute to a minute and a half, longer with weak Wi-Fi devices. Three run at a time. The log at the bottom shows what is happening, on any page.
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

## Connect an AI

Lineman works with any AI app that supports [MCP](https://modelcontextprotocol.io), an open standard for connecting tools. The app reaches Lineman through a small helper program, `lineman-mcp`, which is installed with it. You tell the app where the helper is, once.

| | |
|---|---|
| [Claude desktop](#claude-desktop), [Claude Code](#claude-code) | Tested |
| [Ollama](#ollama), a model on your own computer | Tested. Built in, no MCP app needed |
| [Another MCP app, or n8n](#another-app) | Should work. Please say how it went |

### Claude desktop

1. **Copy your setup text.** In Lineman, open the **AI** page, choose **Claude desktop**, and click **Copy**. It has the right path for your computer.
2. **Open the config file.** In Claude desktop, go to **Settings**, **Developer**, **Edit Config**. A folder opens with `claude_desktop_config.json` in it. Make a copy of that file first, then open the original in a text editor such as Notepad.
3. **Add Lineman.**

   If the file is empty or has only `{}`, replace that with the text you copied:

   ```json
   {
     "mcpServers": {
       "lineman": {
         "command": "C:\\Users\\you\\AppData\\Local\\Programs\\Lineman\\lineman-mcp.exe"
       }
     }
   }
   ```

   If it already has an `mcpServers` section, don't paste over it. Add only the `"lineman"` part inside that section, with a comma between it and the next one:

   ```json
   {
     "mcpServers": {
       "lineman": {
         "command": "C:\\Users\\you\\AppData\\Local\\Programs\\Lineman\\lineman-mcp.exe"
       },
       "another-server": {
         "command": "it stays as it was"
       }
     }
   }
   ```

   If the file has other settings but no `mcpServers`, add the `"mcpServers": { … }` part next to them, without the outermost braces of the text you copied, and again with a comma between. On Windows, every `\` in a path is written twice.
4. **Save the file, and quit Claude desktop completely.** Closing its window isn't enough, because it keeps running. On Windows, right-click its icon by the clock and choose **Quit**. On a Mac, press Cmd+Q.
5. **Start Claude desktop again.** It reads the file only when it starts.
6. **Try it.** Ask: *Use Lineman to show its status.* It should list your networks.

### Claude Code

Run the command that the **AI** page shows for Claude Code, once. On Windows it looks like this:

    claude mcp add --scope user lineman -- "C:\Users\you\AppData\Local\Programs\Lineman\lineman-mcp.exe"

Then start a new Claude Code session.

### Ollama

If you have [Ollama](https://ollama.com) and a model that can use tools, nothing needs setting up. On the **AI** page, choose **Ollama**, click **Copy**, and paste the command in PowerShell or a terminal. It looks like this, with the full path in front:

    lineman-cli ask "What is on my network?"
    lineman-cli ask "Which devices have a web page?" --model qwen3.5:4b

Your scan results stay on your computer. The model only reads past scans, unless you add `--live`, which lets it use every tool, such as ping and scan. It prints each tool it calls.

Which model matters. On a laptop with an 8 GB graphics card, `qwen3.5:4b` got its facts right in 6 to 22 seconds, with small slips in the wording. `qwen3.5:9b` did too, more slowly. `llama3.2:3b` gave a wrong answer. Without `--model`, Lineman picks the largest installed one that fits such a card. Check what a small model says against what Lineman shows.

### Another app

- **On the same computer:** set it to start `lineman-mcp`, with the full path that the **AI** page shows. Most apps use the same `mcpServers` form as Claude desktop.
- **On another computer, or n8n:** run `lineman-cli serve` and connect to its address with the token. See [Without a window](#without-a-window).

### If it doesn't work

| What you see | What to do |
|---|---|
| "lineman couldn't start. Its command wasn't found." | The path in the config is wrong. Copy it again from the **AI** page. It must be the full path. If you changed from the source to the installer, the path is new. |
| Claude desktop complains about the config file, or your other servers are gone too | There is a typing mistake in it, usually a missing or extra comma. Compare it with the copy you made. |
| Claude says it has no Lineman | Quit Claude desktop completely, as in step 4, and start it again. |
| Claude says a network isn't ticked | In Lineman, go to **Networks** and tick **AI** next to it. No restart is needed. |

Before you update Lineman on Windows, close its window, quit Claude desktop, and end any Claude Code sessions. Windows can't replace the helper while it is running.

## Ask about your network

First, in Lineman:

1. Scan the network once, so there is something to ask about.
2. On the **Networks** page, tick **AI** next to each network that the AI may scan. The tick is only a permission. It doesn't select the network or start a scan.

Then ask in your own words. You don't need the names of any tools. If the AI doesn't think of Lineman by itself, say "use Lineman".

**What is there**
- What's on my network?
- Which devices are Raspberry Pis?
- What is 192.168.1.50, and what is it running?
- Which subnet has the shipping label printer, and which switch port is it on?

**What changed**
- What changed since the last scan?
- Is there anything new on VLAN 20?
- Which devices haven't answered lately?

**What to look at**
- Is anything on my network worth worrying about?
- Which devices still have Telnet open?
- Are any certificates about to expire?

**What is wrong**
- Why can't I reach 10.1.20.5 on port 443?
- Is the internet down, or is it DNS?
- Ping the router ten times. Is it losing packets?

**Do something**
- Scan VLAN 20 now.
- Check every port on 192.168.1.50.
- Call 192.168.1.50 "Workshop printer".
- Wake up the backup server.

**Good to know**
- Most answers come from the last scan and send nothing to your network. The answer includes how old the scan is. Ask for a new one when that matters.
- "Didn't answer" isn't the same as "off". Phones and other Wi-Fi devices sleep and miss scans.
- The kind of device is a guess, such as "likely a Raspberry Pi". Correct it by giving the device a name of your own.
- The window can be closed. When it is open, its log shows what the AI asked for.

### What the AI may do

| | |
|---|---|
| Look at past scans, the map, and changes | Always |
| Scan, or send Wake-on-LAN | Only on networks you tick in the Networks list |
| Read a router over SNMP | Only ones you added, or on ticked networks |
| Ping, trace, DNS, who owns it, or check one port | Any address |
| Add a network, tick one, or see a community name | Never |
| Name a device or add a note | Yes |

Its calls are listed on the **AI** page and kept in `~/.lineman/ai-log.jsonl`. Whatever the AI reads, such as device names, addresses, and scan results, goes to the company that runs it. With Claude, that is Anthropic. With Ollama, it stays on your computer. Check your employer's rules first if these are work networks.

## Without a window

For a server or a Raspberry Pi, run it from the source and use `.venv/bin/lineman-cli`. The installers bring it too, next to Lineman itself. `lineman-cli --help` lists everything. For example:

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
