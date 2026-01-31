# RPI Flasher CLI

A command-line tool for managing, building, and flashing Raspberry Pi DietPi images.

## Installation

```bash
pip install click pyyaml requests beautifulsoup4 rich pydantic fs lxml
```

## Usage

The CLI provides 6 main commands:

### 1. List Available Images

List all available DietPi images from the official repository:

```bash
python cli.py images
```

### 2. List Connected Devices

List all connected storage devices (macOS only):

```bash
python cli.py devices
```

### 3. List Builtin Templates

List all available Jinja2 templates:

```bash
python cli.py templates
```

### 4. Download Image

Download a DietPi image from a URL:

```bash
# Download to temp folder
python cli.py download --url https://dietpi.com/downloads/images/DietPi_RPi1-ARMv6-Trixie.img.xz

# Download to specific location
python cli.py download --url https://dietpi.com/downloads/images/DietPi_RPi1-ARMv6-Trixie.img.xz --output /path/to/image.img.xz
```

### 5. Build Image

Build a configured DietPi image with your custom settings:

```bash
# Build from local image
python cli.py build --image /path/to/image.img.xz --values input/pi-alpha.yaml -v

# Build from URL
python cli.py build --url https://dietpi.com/downloads/images/DietPi_RPi1-ARMv6-Trixie.img.xz --values input/pi-alpha.yaml -v

# Specify custom output path
python cli.py build --image /path/to/image.img --values input/pi-alpha.yaml --output /path/to/output.img -v
```

Options:
- `--image`: Path to local image file
- `--url`: URL to download image from (mutually exclusive with --image)
- `--template`: Template name or path (can be specified multiple times)
- `--values`: Path to values YAML file (required)
- `--output`: Output path for processed image
- `-v, --verbose`: Enable verbose output

### 6. Flash Image

Build and flash a configured image directly to a device:

```bash
# Flash with confirmation prompt
python cli.py flash --image /path/to/image.img.xz --values input/pi-alpha.yaml --dev /dev/disk4 -v

# Flash from URL without confirmation
python cli.py flash --url https://dietpi.com/downloads/images/DietPi_RPi1-ARMv6-Trixie.img.xz --values input/pi-alpha.yaml --dev /dev/disk4 -v -y
```

Options:
- `--image`: Path to local image file
- `--url`: URL to download image from (mutually exclusive with --image)
- `--template`: Template name or path (can be specified multiple times)
- `--values`: Path to values YAML file (required)
- `--dev`: Device path to flash to (required, e.g., /dev/disk4)
- `--output`: Output path for processed image (optional)
- `-v, --verbose`: Enable verbose output
- `-y, --yes`: Skip confirmation prompt

## Values File Format

Create a YAML file with your configuration:

```yaml
image_name: DietPi_RPi1-ARMv6-Trixie.img.xz
hostname: pi-alpha
address: "192.168.8.11"
mask: "255.255.255.0"
gateway: "192.168.8.1"
dns: "192.168.8.1"
password: "YourSecurePassword"
```

## Template Format

Templates use Jinja2 syntax. The first line should specify the target file path:

```jinja
# /dietpi.txt
# ... rest of template content ...
```

Available template variables:
- `{{ hostname }}`
- `{{ password }}`
- `{{ address }}`
- `{{ mask }}`
- `{{ gateway }}`
- `{{ dns }}`
- `{{ ssh_pubkey }}`

## Examples

### Complete Workflow

1. List available images:
   ```bash
   python cli.py images
   ```

2. List connected devices:
   ```bash
   python cli.py devices
   ```

3. Download and flash in one command:
   ```bash
   python cli.py flash \
     --url https://dietpi.com/downloads/images/DietPi_RPi1-ARMv6-Trixie.img.xz \
     --values input/pi-alpha.yaml \
     --dev /dev/disk4 \
     -v
   ```

### Build Multiple Images

```bash
for config in input/*.yaml; do
  python cli.py build \
    --url https://dietpi.com/downloads/images/DietPi_RPi1-ARMv6-Trixie.img.xz \
    --values "$config" \
    -v
done
```

## Notes

- The tool requires root/sudo privileges for flashing to devices
- Device flashing is destructive - all data on the target device will be lost
- Always verify the device path before flashing (`--dev` option)
- Use `-v` flag for detailed progress information
- Downloaded images are cached in the temp folder to avoid re-downloading
