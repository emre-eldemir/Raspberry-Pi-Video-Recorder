#!/bin/bash

echo "=========================================="
echo "E-Paper Monitor Installation Script"
echo "=========================================="
echo ""

# Color codes
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

# Error check function
check_error() {
    if [ $? -ne 0 ]; then
        echo -e "${RED}❌ Error: $1${NC}"
        exit 1
    else
        echo -e "${GREEN}✅ Success: $1${NC}"
    fi
}

# Root check
if [ "$EUID" -eq 0 ]; then
    echo -e "${RED}Do not run this script as root!${NC}"
    echo "Run as normal user: ./install.sh"
    exit 1
fi

# Get script directory and current user
SCRIPT_DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" && pwd )"
CURRENT_USER="$USER"

echo -e "${YELLOW}Detected configuration:${NC}"
echo "  User: $CURRENT_USER"
echo "  Base directory: $SCRIPT_DIR"
echo ""

echo -e "${YELLOW}1. Updating system...${NC}"
sudo apt-get update
check_error "System update"

echo ""
echo -e "${YELLOW}2. Installing required system packages...${NC}"
echo "   - python3-pip, python3-full, python3-venv"
echo "   - python3-pil, python3-numpy"
echo "   - fonts-dejavu-core, git"
echo "   - swig (for GPIO library)"
echo "   - liblgpio-dev, python3-lgpio (Raspberry Pi 5 GPIO)"
echo "   - ffmpeg (for video recording)"
echo "   - v4l-utils (for USB capture card)"
sudo apt-get install -y python3-pip python3-full python3-venv python3-pil python3-numpy fonts-dejavu-core git swig liblgpio-dev python3-lgpio ffmpeg v4l-utils
check_error "System packages"

echo ""
echo -e "${YELLOW}3. Creating virtual environment...${NC}"
cd "$SCRIPT_DIR"

if [ ! -d "venv" ]; then
    python3 -m venv venv
    check_error "Creating virtual environment"
else
    echo -e "${GREEN}Virtual environment already exists${NC}"
fi

echo ""
echo -e "${YELLOW}4. Installing Python libraries...${NC}"
echo "   - psutil, gpiozero, pillow"
echo "   - RPi.GPIO, spidev, lgpio"
echo "   - from requirements.txt..."
source venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
check_error "Python libraries"

# Install lgpio separately (important for Raspberry Pi 5)
echo ""
echo -e "${YELLOW}4.1. Installing lgpio library (for Raspberry Pi 5)...${NC}"
pip install lgpio
if [ $? -ne 0 ]; then
    echo -e "${YELLOW}⚠️  Issue installing lgpio, but continuing...${NC}"
else
    echo -e "${GREEN}✅ lgpio installed successfully${NC}"
fi

echo ""
echo -e "${YELLOW}5. Checking Waveshare e-Paper library...${NC}"
if [ ! -d "$HOME/e-Paper" ]; then
    echo "Downloading Waveshare library..."
    cd ~
    git clone https://github.com/waveshare/e-Paper.git
    check_error "Downloading Waveshare library"

    cd e-Paper/RaspberryPi_JetsonNano/python
    source "$SCRIPT_DIR/venv/bin/activate"
    pip install .
    check_error "Installing Waveshare library"
else
    echo -e "${GREEN}Waveshare library already installed${NC}"
fi

echo ""
echo -e "${YELLOW}6. Setting file permissions...${NC}"
chmod +x "$SCRIPT_DIR/epaper_monitor.py"
check_error "File permissions"

echo ""
echo -e "${YELLOW}7. Checking user permissions...${NC}"
if groups $USER | grep -q '\bgpio\b'; then
    echo -e "${GREEN}User is in GPIO group${NC}"
else
    echo -e "${YELLOW}Adding user to GPIO group...${NC}"
    sudo usermod -a -G gpio,spi $USER
    echo -e "${GREEN}✅ Added to GPIO and SPI groups${NC}"
    echo -e "${YELLOW}⚠️  Reboot system for changes to take effect: sudo reboot${NC}"
fi

echo ""
echo -e "${YELLOW}8. Checking SPI status...${NC}"
if lsmod | grep -q spi_; then
    echo -e "${GREEN}SPI is already enabled${NC}"
else
    echo -e "${YELLOW}⚠️  SPI is not enabled. Please enable manually:${NC}"
    echo "  sudo raspi-config"
    echo "  Interface Options > SPI > Enable"
    echo "  Then reboot system: sudo reboot"
fi

echo ""
echo -e "${YELLOW}9. Creating required directories...${NC}"
mkdir -p "$SCRIPT_DIR/videos"
mkdir -p "$SCRIPT_DIR/stream"
mkdir -p "$SCRIPT_DIR/logs"
check_error "Creating directories"

echo ""
echo -e "${YELLOW}10. Configuring systemd service...${NC}"
# Create service file from template with current user and directory
SERVICE_FILE="$SCRIPT_DIR/epaper-monitor.service.configured"
cat > "$SERVICE_FILE" << EOF
[Unit]
Description=E-Paper Monitor Service
After=network.target

[Service]
Type=simple
User=$CURRENT_USER
WorkingDirectory=$SCRIPT_DIR
ExecStart=$SCRIPT_DIR/venv/bin/python3 $SCRIPT_DIR/epaper_monitor.py
Restart=always
RestartSec=10
StandardOutput=journal
StandardError=journal
# Environment variable to override base directory if needed
# Environment=RECORDER_BASE_DIR=/path/to/custom/location

[Install]
WantedBy=multi-user.target
EOF
check_error "Creating configured service file"

echo ""
echo "=========================================="
echo -e "${GREEN}✅ Installation complete!${NC}"
echo "=========================================="
echo ""
echo -e "${YELLOW}Configuration files created:${NC}"
echo "  - config.py: All settings are configurable here"
echo "  - epaper-monitor.service.configured: Ready for installation"
echo ""
echo -e "${YELLOW}To run the program:${NC}"
echo "  cd $SCRIPT_DIR"
echo "  sudo venv/bin/python3 epaper_monitor.py"
echo ""
echo -e "${YELLOW}Note: 'sudo' is required for GPIO access!${NC}"
echo ""
echo -e "${YELLOW}To set up service for auto-start:${NC}"
echo "  sudo cp $SCRIPT_DIR/epaper-monitor.service.configured /etc/systemd/system/epaper-monitor.service"
echo "  sudo systemctl daemon-reload"
echo "  sudo systemctl enable epaper-monitor.service"
echo "  sudo systemctl start epaper-monitor.service"
echo ""
echo -e "${YELLOW}⚠️  Important Reminders:${NC}"
echo "  1. Enable SPI: sudo raspi-config > Interface Options > SPI"
echo "  2. Reboot system for GPIO/SPI group changes: sudo reboot"
echo "  3. Don't forget to use 'sudo' on first run!"
echo ""
echo -e "${YELLOW}Configuration:${NC}"
echo "  - Edit config.py to customize settings"
echo "  - Videos saved to: $SCRIPT_DIR/videos/"
echo "  - Stream files: $SCRIPT_DIR/stream/"
echo "  - Logs saved to: $SCRIPT_DIR/logs/"
echo ""
echo -e "${GREEN}E-Paper HAT info: 2.7\" (176x264 pixels)${NC}"
echo ""
