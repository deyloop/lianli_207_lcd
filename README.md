# Lian Li Lancool 207 LCD Driver

A Linux driver for the Lian Li Lancool 207 Digital LCD screen. This project enables displaying system stats (CPU, GPU, RAM, Network) on the LCD panel via USB.

## Features

- Real-time CPU and GPU usage monitoring
- Temperature tracking for CPU and GPU
- RAM usage display
- Network I/O statistics
- 3-minute historical graphs
- Custom background image support

## Requirements

- Python 3.12+
- USB access to the Lian Li Lancool 207 Digital device
- NVIDIA GPU with `nvidia-smi` (for GPU stats)

## Installation

### Development

```bash
uv sync
```

### System-wide with systemd

```bash
sudo ./install.sh /path/to/background.jpg
```

## Usage

### Running the driver

```bash
lcd-driver <background_image>
```

### Themes

Set `LCD_THEME` (in a systemd drop-in, like the Basalt settings below) to pick a look:

- `classic` (default): your background image and the original colours
- `basalt`: dark hexagonal basalt columns with an ember glow
- `aurora`: a night sky with teal and violet aurora light
- `dusk`: a synthwave sunset with a perspective grid

The themes other than `classic` draw their own background, so the image argument is ignored.

### Basalt mode

If you run a [Basalt](https://github.com/jesdga95/basalt) LLM server on the same machine, the screen
switches to a Basalt view while the server has a model loaded or loading: the model and its state,
live and best decode/prefill rates with 60 s charts, the expert map, the running or last request,
the VRAM and RAM split, and the running totals. It goes back to the system stats when the model
unloads or the server stops.

It is off until the driver knows the server's API key. Set it in a systemd drop-in:

```bash
sudo systemctl edit lcd-driver
```

```ini
[Service]
Environment=BASALT_URL=http://127.0.0.1:8080
Environment=BASALT_API_KEY_FILE=/path/to/basalt/api-key
```

`BASALT_API_KEY` works too, instead of the file. The driver reads `/api/state/stream`, the same feed
as Basalt's web page.

### Checking status

```bash
journalctl -u lcd-driver -f
```

### Reinstalling after changes

```bash
sudo ./reinstall.sh
```

### Uninstalling

```bash
sudo ./uninstall.sh
```

## Documentation

- [PROTOCOL.md](PROTOCOL.md) - USB protocol documentation
- [AGENTS.md](AGENTS.md) - Development guidelines for AI agents

## Legal

This software is **not** affiliated with, endorsed, or supported by Lian Li or its affiliates.

This project is a reverse-engineered driver developed independently to bring Linux support to the Lian Li Lancool 207 Digital LCD screen, a product that was not originally intended to work on the Linux platform. The protocol was analyzed through reverse engineering of the Windows driver and USB traffic.

This software is provided in good faith to enable Linux users to utilize their hardware. Use at your own risk.

## License

MIT License - see [LICENSE.md](LICENSE.md)
