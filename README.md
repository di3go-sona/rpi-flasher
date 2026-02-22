# rpi-flasher

![Flash Demo](docs/flash.tape.gif)

## Installation

Install directly from the repository using pip:

```bash
pip install git+https://github.com/di3go-sona/rpi-flasher.git
```

## Usage

Create a configuration file (e.g., `configs/rpi.example.yaml`):

```yaml
global:
  url: https://dietpi.com/downloads/images/DietPi_RPi1-ARMv6-Trixie.img.xz
  device: /dev/null
  templates:
    - dietpi.txt.j2
values:
  hostname: rpi
  address: 192.168.0.11
  mask: 255.255.255.0
  gateway: 192.168.0.1
  dns: 192.168.0.1
  password: dietpi
```

Then run the flasher:

```bash
rpi-flasher flash --config configs/rpi.example.yaml
```

## Contribution

This is a personal project that I developed cause I hate GUIs and I didn't want to manually configure dietpi over and over.

Any issue or pull request is welcome, if the project gets enough following I might consider dedicating more time to it !
