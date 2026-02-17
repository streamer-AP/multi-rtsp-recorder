#!/bin/bash
set -e

echo "=== Multi RTSP Recorder Installation ==="
echo ""

PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
INSTALL_DIR="/opt/multi-rtsp-recorder"

# 1. Check FFmpeg
echo "1. Checking FFmpeg..."
if command -v ffmpeg &>/dev/null; then
    echo "   FFmpeg found: $(ffmpeg -version 2>&1 | head -1)"
else
    echo "   FFmpeg not found. Attempting to install..."
    if command -v dnf &>/dev/null; then
        sudo dnf install -y ffmpeg || {
            echo "   Failed to install via dnf. Trying alternative method..."
            sudo dnf install -y https://download1.rpmfusion.org/free/el/rpmfusion-free-release-9.noarch.rpm 2>/dev/null || true
            sudo dnf install -y ffmpeg
        }
    elif command -v yum &>/dev/null; then
        sudo yum install -y ffmpeg
    elif command -v apt-get &>/dev/null; then
        sudo apt-get update && sudo apt-get install -y ffmpeg
    else
        echo "   ERROR: Cannot install FFmpeg automatically."
        echo "   Please install FFmpeg manually and re-run this script."
        exit 1
    fi
    echo "   FFmpeg installed: $(ffmpeg -version 2>&1 | head -1)"
fi

# 2. Install Python dependencies
echo ""
echo "2. Installing Python dependencies..."
pip3 install -r "$PROJECT_DIR/requirements.txt"
echo "   Python dependencies installed."

# 3. Create data directories
echo ""
echo "3. Creating data directories..."
sudo mkdir -p /data/recordings
sudo mkdir -p /data/status
sudo mkdir -p /data/logs
sudo mkdir -p /tmp/rtsp-recorder

sudo chown -R "$(whoami):$(id -gn)" /data
echo "   Directories created."

# 4. Copy project to install directory (optional)
echo ""
echo "4. Setting file permissions..."
chmod +x "$PROJECT_DIR/scripts/"*.sh
if [ -f "$PROJECT_DIR/config.yaml" ]; then
    chmod 600 "$PROJECT_DIR/config.yaml"
fi
echo "   Permissions set."

# 5. Setup config if not exists
echo ""
echo "5. Checking configuration..."
if [ ! -f "$PROJECT_DIR/config.yaml" ]; then
    echo "   No config.yaml found. Copying example..."
    cp "$PROJECT_DIR/config.yaml.example" "$PROJECT_DIR/config.yaml"
    chmod 600 "$PROJECT_DIR/config.yaml"
    echo "   IMPORTANT: Edit config.yaml with your RTSP stream URLs before starting!"
else
    echo "   config.yaml found."
fi

# 6. Install systemd service
echo ""
echo "6. Installing systemd service..."
# Update service file paths to current project directory
sed "s|/opt/multi-rtsp-recorder|$PROJECT_DIR|g" \
    "$PROJECT_DIR/systemd/rtsp-recorder.service" | \
    sudo tee /etc/systemd/system/rtsp-recorder.service > /dev/null
sudo systemctl daemon-reload
sudo systemctl enable rtsp-recorder
echo "   Systemd service installed and enabled."

# 7. Validate config
echo ""
echo "7. Validating configuration..."
cd "$PROJECT_DIR"
python3 main.py --test-config || echo "   WARNING: Config validation failed. Please edit config.yaml."

echo ""
echo "=== Installation Complete ==="
echo ""
echo "Next steps:"
echo "  1. Edit config.yaml with your RTSP stream URLs"
echo "  2. Start the service: sudo systemctl start rtsp-recorder"
echo "  3. Check status: sudo systemctl status rtsp-recorder"
echo "  4. View logs: journalctl -u rtsp-recorder -f"
