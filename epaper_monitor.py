#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Raspberry Pi Video Recorder with E-Paper Display.

This module provides video recording and streaming functionality
with system monitoring displayed on a Waveshare e-Paper HAT.
"""

import sys
import time
import logging
import logging.handlers
from datetime import datetime
from pathlib import Path
from typing import Optional, List, Tuple
from contextlib import contextmanager

import psutil
import socket
import subprocess
import signal
from gpiozero import Button
from PIL import Image, ImageDraw, ImageFont

# Import configuration
from config import config, Config

# Waveshare e-Paper library - 2.7" model (Red color supported)
from waveshare_epd import epd2in7b as epd_module


# =============================================================================
# Logging Setup
# =============================================================================

def setup_logging(cfg: Config) -> logging.Logger:
    """
    Configure logging with console and optional file output.

    Args:
        cfg: Configuration object containing logging settings.

    Returns:
        Configured logger instance.
    """
    logger = logging.getLogger('recorder')
    logger.setLevel(getattr(logging, cfg.logging.level.upper()))

    # Console handler
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(logging.DEBUG)
    formatter = logging.Formatter(cfg.logging.format, cfg.logging.date_format)
    console_handler.setFormatter(formatter)
    logger.addHandler(console_handler)

    # File handler (optional)
    if cfg.logging.log_to_file:
        log_file = cfg.paths.logs_dir / cfg.logging.log_filename
        file_handler = logging.handlers.RotatingFileHandler(
            log_file,
            maxBytes=cfg.logging.max_log_size_mb * 1024 * 1024,
            backupCount=cfg.logging.backup_count
        )
        file_handler.setLevel(logging.DEBUG)
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)

    return logger


# Initialize logger
logger = setup_logging(config)
logger.info("2.7\" e-Paper HAT module loaded (Black-Red-White)")


# =============================================================================
# Global State
# =============================================================================

# E-Paper display instance
epd: Optional[object] = None

# Recording state
recording_process: Optional[subprocess.Popen] = None
recording_active: bool = False
recording_start_time: Optional[datetime] = None
recording_log_handle: Optional[object] = None

# Streaming state
streaming_process: Optional[subprocess.Popen] = None
streaming_active: bool = False
streaming_url: str = ""
http_server_process: Optional[subprocess.Popen] = None

# UI state
last_button_pressed: str = ""


# =============================================================================
# System Metrics Functions
# =============================================================================

def get_cpu_usage() -> float:
    """
    Get current CPU usage percentage.

    Returns:
        CPU usage as a percentage (0-100).
    """
    return psutil.cpu_percent(interval=config.system.cpu_sample_interval)


def get_ram_usage() -> Tuple[float, float, float]:
    """
    Get RAM usage information.

    Returns:
        Tuple of (used_gb, total_gb, percent).
    """
    ram = psutil.virtual_memory()
    used_gb = ram.used / (1024**3)
    total_gb = ram.total / (1024**3)
    percent = ram.percent
    return used_gb, total_gb, percent


def get_disk_usage() -> Tuple[float, float, float]:
    """
    Get disk usage information for root partition.

    Returns:
        Tuple of (used_gb, total_gb, percent).
    """
    disk = psutil.disk_usage('/')
    used_gb = disk.used / (1024**3)
    total_gb = disk.total / (1024**3)
    percent = disk.percent
    return used_gb, total_gb, percent


def check_disk_space() -> bool:
    """
    Check if there's enough disk space for recording.

    Returns:
        True if free space is above threshold, False otherwise.
    """
    disk = psutil.disk_usage('/')
    free_percent = 100 - disk.percent
    return free_percent >= config.system.disk_threshold_percent


def get_ip_address() -> str:
    """
    Get the device's IP address.

    Returns:
        IP address string or "No Connection" if unavailable.
    """
    try:
        if config.network.ip_detection_method == "socket":
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect((
                    config.network.ip_detection_host,
                    config.network.ip_detection_port
                ))
                return s.getsockname()[0]
        else:
            # Alternative: get IP from hostname (no external dependency)
            hostname = socket.gethostname()
            try:
                return socket.gethostbyname(hostname)
            except socket.gaierror:
                return "No Connection"
    except (OSError, socket.error) as e:
        logger.warning(f"Failed to get IP address: {e}")
        return "No Connection"


# =============================================================================
# Recording Functions
# =============================================================================

@contextmanager
def open_log_file(log_path: Path):
    """
    Context manager for safely opening log files.

    Args:
        log_path: Path to the log file.

    Yields:
        Open file handle.
    """
    handle = None
    try:
        handle = open(log_path, 'w')
        yield handle
    finally:
        if handle:
            handle.close()


def start_recording() -> bool:
    """
    Start video recording.

    Returns:
        True if recording started successfully, False otherwise.
    """
    global recording_process, recording_active, recording_start_time
    global recording_log_handle, last_button_pressed

    if recording_active:
        logger.warning("Already recording!")
        return False

    # Check disk space
    if not check_disk_space():
        logger.error("Not enough disk space! Recording failed.")
        last_button_pressed = f"ERROR: Disk full! (>{config.system.disk_threshold_percent}%)"
        return False

    try:
        # Generate filename with timestamp
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        output_file = config.paths.videos_dir / f"capture_{timestamp}.mp4"
        log_file = config.paths.videos_dir / f"capture_{timestamp}.log"

        # Build ffmpeg command
        cmd = [
            'ffmpeg',
            '-f', 'v4l2',
            '-input_format', config.capture.input_format,
            '-video_size', config.recording.resolution,
            '-framerate', str(config.recording.fps),
            '-i', config.capture.device,
            '-c:v', config.recording.codec,
            '-preset', config.recording.preset,
            '-crf', str(config.recording.crf),
            '-y',
            str(output_file)
        ]

        # Open log file with proper handling
        recording_log_handle = open(log_file, 'w')

        # Start ffmpeg process
        recording_process = subprocess.Popen(
            cmd,
            stdout=recording_log_handle,
            stderr=subprocess.STDOUT
        )

        recording_active = True
        recording_start_time = datetime.now()
        logger.info(f"Video recording started: {output_file}")
        logger.debug(f"Log file: {log_file}")
        return True

    except FileNotFoundError as e:
        logger.error(f"ffmpeg not found: {e}")
        _cleanup_recording_state()
        last_button_pressed = "ERROR: ffmpeg not found"
        return False
    except PermissionError as e:
        logger.error(f"Permission denied: {e}")
        _cleanup_recording_state()
        last_button_pressed = "ERROR: Permission denied"
        return False
    except OSError as e:
        logger.error(f"OS error starting recording: {e}")
        _cleanup_recording_state()
        last_button_pressed = "ERROR: Recording failed"
        return False


def _cleanup_recording_state() -> None:
    """Clean up recording state after an error."""
    global recording_active, recording_log_handle
    recording_active = False
    if recording_log_handle:
        try:
            recording_log_handle.close()
        except Exception:
            pass
        recording_log_handle = None


def stop_recording() -> None:
    """Stop video recording gracefully."""
    global recording_process, recording_active, recording_start_time, recording_log_handle

    if not recording_active or recording_process is None:
        logger.warning("No active recording!")
        return

    try:
        # Send SIGINT for graceful shutdown
        recording_process.send_signal(signal.SIGINT)
        recording_process.wait(timeout=config.system.process_timeout)

        duration = (datetime.now() - recording_start_time).total_seconds()
        logger.info(f"Video recording stopped. Duration: {duration:.1f} seconds")

    except subprocess.TimeoutExpired:
        logger.warning("Recording process did not stop gracefully, killing...")
        recording_process.kill()
        recording_process.wait()
    except ProcessLookupError:
        logger.warning("Recording process already terminated")
    except OSError as e:
        logger.error(f"Error stopping recording: {e}")
        if recording_process:
            try:
                recording_process.kill()
            except Exception:
                pass
    finally:
        # Always clean up state
        recording_active = False
        recording_process = None
        recording_start_time = None
        if recording_log_handle:
            try:
                recording_log_handle.close()
            except Exception:
                pass
            recording_log_handle = None


def get_recording_duration() -> str:
    """
    Get the current recording duration as a formatted string.

    Returns:
        Duration in "MM:SS" format.
    """
    if recording_active and recording_start_time:
        duration = (datetime.now() - recording_start_time).total_seconds()
        minutes = int(duration // 60)
        seconds = int(duration % 60)
        return f"{minutes:02d}:{seconds:02d}"
    return "00:00"


# =============================================================================
# Streaming Functions
# =============================================================================

def _clean_hls_directory(hls_dir: Path) -> None:
    """
    Safely clean HLS directory of old stream files.

    Only removes files with expected HLS extensions to prevent
    accidental deletion of other files.

    Args:
        hls_dir: Path to the HLS streaming directory.
    """
    # Only delete files with these safe extensions
    safe_extensions = {'.m3u8', '.ts', '.html'}

    if not hls_dir.is_dir():
        logger.warning(f"HLS directory does not exist: {hls_dir}")
        return

    for file_path in hls_dir.iterdir():
        # Skip directories
        if file_path.is_dir():
            continue

        # Only delete files with safe extensions
        if file_path.suffix.lower() in safe_extensions:
            try:
                file_path.unlink()
                logger.debug(f"Removed old HLS file: {file_path.name}")
            except PermissionError:
                logger.warning(f"Permission denied deleting: {file_path}")
            except OSError as e:
                logger.warning(f"Failed to delete {file_path}: {e}")
        else:
            logger.debug(f"Skipping non-HLS file: {file_path.name}")


def _generate_stream_html(hls_dir: Path) -> None:
    """
    Generate the HTML page for stream viewing.

    Args:
        hls_dir: Path to the HLS streaming directory.
    """
    # Use pinned version of hls.js for security
    hls_js_url = config.streaming.hls_js_url

    html_content = f'''<!DOCTYPE html>
<html>
<head>
    <title>Live Stream</title>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <!-- hls.js pinned to version {config.streaming.hls_js_version} for security -->
    <script src="{hls_js_url}"></script>
</head>
<body style="margin:0;background:#000;">
    <video id="video" controls autoplay style="width:100%;height:100vh;"></video>
    <script>
        var video = document.getElementById('video');
        if(Hls.isSupported()) {{
            var hls = new Hls();
            hls.loadSource('/stream.m3u8');
            hls.attachMedia(video);
        }} else if (video.canPlayType('application/vnd.apple.mpegurl')) {{
            video.src = '/stream.m3u8';
        }}
    </script>
</body>
</html>'''

    html_path = hls_dir / 'index.html'
    with open(html_path, 'w', encoding='utf-8') as f:
        f.write(html_content)


def start_streaming() -> bool:
    """
    Start HTTP video streaming using HLS.

    Returns:
        True if streaming started successfully, False otherwise.
    """
    global streaming_process, streaming_active, streaming_url
    global last_button_pressed, http_server_process

    if streaming_active:
        logger.warning("Already streaming!")
        return False

    try:
        ip_address = get_ip_address()
        hls_dir = config.paths.stream_dir

        # Ensure HLS directory exists
        hls_dir.mkdir(parents=True, exist_ok=True)

        # Clean old HLS files safely
        _clean_hls_directory(hls_dir)

        # Build ffmpeg HLS streaming command
        ffmpeg_cmd = [
            'ffmpeg',
            '-f', 'v4l2',
            '-input_format', config.capture.input_format,
            '-video_size', config.streaming.resolution,
            '-framerate', str(config.streaming.fps),
            '-i', config.capture.device,
            '-c:v', config.streaming.codec,
            '-preset', config.streaming.preset,
            '-tune', 'zerolatency',
            '-g', str(config.streaming.fps),  # Keyframe interval
            '-f', 'hls',
            '-hls_time', str(config.streaming.hls_time),
            '-hls_list_size', str(config.streaming.hls_list_size),
            '-hls_flags', 'delete_segments',
            str(hls_dir / 'stream.m3u8')
        ]

        # Start ffmpeg
        streaming_process = subprocess.Popen(
            ffmpeg_cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL
        )

        # Wait for ffmpeg to initialize
        time.sleep(config.system.stream_startup_delay)

        # Generate HTML viewer page
        _generate_stream_html(hls_dir)

        # Start HTTP server
        http_cmd = [
            sys.executable, '-m', 'http.server',
            str(config.streaming.port),
            '--directory', str(hls_dir)
        ]

        http_server_process = subprocess.Popen(
            http_cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL
        )

        streaming_active = True
        streaming_url = f"http://{ip_address}:{config.streaming.port}"
        logger.info(f"Streaming started: {streaming_url}")
        return True

    except FileNotFoundError as e:
        logger.error(f"Required program not found: {e}")
        streaming_active = False
        last_button_pressed = "ERROR: ffmpeg not found"
        return False
    except PermissionError as e:
        logger.error(f"Permission denied: {e}")
        streaming_active = False
        last_button_pressed = "ERROR: Permission denied"
        return False
    except OSError as e:
        logger.error(f"OS error starting stream: {e}")
        streaming_active = False
        last_button_pressed = "ERROR: Stream failed"
        return False


def stop_streaming() -> None:
    """Stop HTTP video streaming."""
    global streaming_process, streaming_active, streaming_url, http_server_process

    if not streaming_active:
        logger.warning("No active streaming!")
        return

    # Stop ffmpeg
    if streaming_process:
        try:
            streaming_process.send_signal(signal.SIGINT)
            streaming_process.wait(timeout=config.system.process_timeout)
        except subprocess.TimeoutExpired:
            logger.warning("Streaming process did not stop gracefully, killing...")
            streaming_process.kill()
            streaming_process.wait()
        except ProcessLookupError:
            logger.debug("Streaming process already terminated")
        except OSError as e:
            logger.error(f"Error stopping streaming: {e}")
            try:
                streaming_process.kill()
            except Exception:
                pass

    # Stop HTTP server
    if http_server_process:
        try:
            http_server_process.send_signal(signal.SIGINT)
            http_server_process.wait(timeout=config.system.process_timeout)
        except subprocess.TimeoutExpired:
            logger.warning("HTTP server did not stop gracefully, killing...")
            http_server_process.kill()
            http_server_process.wait()
        except ProcessLookupError:
            logger.debug("HTTP server process already terminated")
        except OSError as e:
            logger.error(f"Error stopping HTTP server: {e}")
            try:
                http_server_process.kill()
            except Exception:
                pass

    logger.info("Streaming stopped")

    streaming_active = False
    streaming_process = None
    http_server_process = None
    streaming_url = ""


# =============================================================================
# Button Handling
# =============================================================================

def button_pressed(button_name: str) -> None:
    """
    Handle button press events.

    Args:
        button_name: Identifier for the pressed button.
    """
    global last_button_pressed, recording_active, streaming_active

    # KEY4: Start/Stop video recording
    if "KEY4" in button_name:
        if recording_active:
            stop_recording()
            last_button_pressed = "Recording stopped"
        else:
            success = start_recording()
            if success:
                last_button_pressed = "Recording..."

    # KEY3: Start/Stop streaming
    elif "KEY3" in button_name:
        if streaming_active:
            stop_streaming()
            last_button_pressed = "Stream stopped"
        else:
            success = start_streaming()
            if success:
                last_button_pressed = "Streaming..."

    else:
        last_button_pressed = f"{button_name} - {datetime.now().strftime('%H:%M:%S')}"

    logger.info(f"{button_name} pressed - {datetime.now().strftime('%H:%M:%S')}")
    update_display()


def setup_buttons() -> List[Button]:
    """
    Configure GPIO buttons for user input.

    Returns:
        List of configured Button objects.
    """
    bounce = config.gpio.bounce_time

    button1 = Button(config.gpio.key1_pin, pull_up=True, bounce_time=bounce)
    button2 = Button(config.gpio.key2_pin, pull_up=True, bounce_time=bounce)
    button3 = Button(config.gpio.key3_pin, pull_up=True, bounce_time=bounce)
    button4 = Button(config.gpio.key4_pin, pull_up=True, bounce_time=bounce)

    button1.when_pressed = lambda: button_pressed(f"KEY1 (GPIO {config.gpio.key1_pin})")
    button2.when_pressed = lambda: button_pressed(f"KEY2 (GPIO {config.gpio.key2_pin})")
    button3.when_pressed = lambda: button_pressed(f"KEY3 (GPIO {config.gpio.key3_pin})")
    button4.when_pressed = lambda: button_pressed(f"KEY4 (GPIO {config.gpio.key4_pin})")

    return [button1, button2, button3, button4]


# =============================================================================
# Display Functions
# =============================================================================

def _load_fonts() -> Tuple[ImageFont.FreeTypeFont, ImageFont.FreeTypeFont, ImageFont.FreeTypeFont]:
    """
    Load fonts for display rendering.

    Returns:
        Tuple of (font_large, font_medium, font_small).
    """
    font_path = Path(config.display.font_path)

    try:
        font_large = ImageFont.truetype(
            str(font_path / 'DejaVuSans-Bold.ttf'),
            config.display.font_large_size
        )
        font_medium = ImageFont.truetype(
            str(font_path / 'DejaVuSans.ttf'),
            config.display.font_medium_size
        )
        font_small = ImageFont.truetype(
            str(font_path / 'DejaVuSans.ttf'),
            config.display.font_small_size
        )
    except (FileNotFoundError, OSError) as e:
        logger.warning(f"Could not load fonts from {font_path}: {e}. Using defaults.")
        font_large = ImageFont.load_default()
        font_medium = ImageFont.load_default()
        font_small = ImageFont.load_default()

    return font_large, font_medium, font_small


def update_display() -> None:
    """Update E-Paper display with current system status."""
    global epd, last_button_pressed

    try:
        # Create image layers
        image_black = Image.new('1', (epd.height, epd.width), 255)
        draw_black = ImageDraw.Draw(image_black)

        image_red = Image.new('1', (epd.height, epd.width), 255)
        draw_red = ImageDraw.Draw(image_red)

        # Load fonts
        font_large, font_medium, font_small = _load_fonts()

        # Layout constants
        margin = 5
        line_height_large = 20
        line_height_medium = 14
        line_height_small = 14

        # Date and time (RED)
        now = datetime.now()
        y_pos = margin
        date_str = now.strftime("%d.%m.%Y")
        time_str = now.strftime("%H:%M:%S")
        draw_red.text((margin, y_pos), f"{date_str}  {time_str}", font=font_large, fill=0)
        y_pos += line_height_large

        # Separator line (BLACK)
        draw_black.line((margin, y_pos, epd.height - margin, y_pos), fill=0, width=1)
        y_pos += 8

        # System info header (RED)
        draw_red.text((margin, y_pos), "SYSTEM INFO:", font=font_small, fill=0)
        y_pos += line_height_small

        # Get system metrics
        cpu_usage = get_cpu_usage()
        used_ram, total_ram, ram_percent = get_ram_usage()
        used_disk, total_disk, disk_percent = get_disk_usage()

        # Metrics row 1 (BLACK)
        draw_black.text((margin, y_pos), f"CPU:{cpu_usage:.0f}%", font=font_medium, fill=0)
        draw_black.text((70, y_pos), f"RAM:{ram_percent:.0f}%", font=font_medium, fill=0)
        draw_black.text((140, y_pos), f"DISK:{disk_percent:.0f}%", font=font_medium, fill=0)
        y_pos += line_height_medium

        # Metrics row 2 - details (BLACK)
        draw_black.text((70, y_pos), f"{used_ram:.1f}/{total_ram:.0f}GB", font=font_small, fill=0)
        draw_black.text((140, y_pos), f"{used_disk:.0f}/{total_disk:.0f}GB", font=font_small, fill=0)
        y_pos += 16

        # Separator line
        draw_black.line((margin, y_pos, epd.height - margin, y_pos), fill=0, width=1)
        y_pos += 8

        # IP address
        ip_address = get_ip_address()
        draw_black.text((margin, y_pos), f"IP: {ip_address}", font=font_small, fill=0)

        # Recording status indicator
        if recording_active:
            rec_duration = get_recording_duration()
            rec_text = f" RECORDING {rec_duration} "
            bbox = font_medium.getbbox(rec_text)
            text_width = bbox[2] - bbox[0]
            text_height = bbox[3] - bbox[1]
            # Red background
            draw_red.rectangle([125, y_pos - 2, 125 + text_width + 6, y_pos + text_height + 4], fill=0)
            # White text on red
            draw_black.rectangle([125, y_pos - 2, 125 + text_width + 6, y_pos + text_height + 4], fill=255)
            draw_black.text((128, y_pos), rec_text, font=font_medium, fill=255)

        y_pos += 18

        # Streaming status
        if streaming_active:
            draw_black.line((margin, y_pos, epd.height - margin, y_pos), fill=0, width=1)
            y_pos += 5
            # LIVE indicator with red background
            live_text = " LIVE "
            bbox = font_medium.getbbox(live_text)
            text_width = bbox[2] - bbox[0]
            text_height = bbox[3] - bbox[1]
            draw_red.rectangle([margin, y_pos - 1, margin + text_width + 4, y_pos + text_height + 3], fill=0)
            draw_black.rectangle([margin, y_pos - 1, margin + text_width + 4, y_pos + text_height + 3], fill=255)
            draw_black.text((margin + 2, y_pos), live_text, font=font_medium, fill=255)

            # Stream URL
            draw_black.text((55, y_pos), f"{streaming_url}", font=font_small, fill=0)
            y_pos += 18

        # Last button pressed
        if last_button_pressed:
            draw_black.line((margin, y_pos, epd.height - margin, y_pos), fill=0, width=2)
            y_pos += 8
            draw_red.text((margin, y_pos), "Last button:", font=font_small, fill=0)
            y_pos += 16
            # Parse button info
            button_parts = last_button_pressed.split(' - ')
            draw_black.text((margin, y_pos), button_parts[0], font=font_medium, fill=0)
            if len(button_parts) > 1:
                y_pos += 16
                draw_black.text((margin, y_pos), f"time: {button_parts[1]}", font=font_small, fill=0)

        # Update display
        epd.display(epd.getbuffer(image_black), epd.getbuffer(image_red))

    except AttributeError as e:
        logger.error(f"Display not initialized: {e}")
    except OSError as e:
        logger.error(f"Display I/O error: {e}")


# =============================================================================
# Main Entry Point
# =============================================================================

def main() -> None:
    """Main application entry point."""
    global epd, last_button_pressed
    buttons: Optional[List[Button]] = None

    try:
        # Initialize E-Paper display
        logger.info("Initializing E-Paper display...")
        epd = epd_module.EPD()
        epd.init()
        epd.Clear()

        logger.info(f"Display size: {epd.width}x{epd.height} pixels")
        logger.info(f"Recording directory: {config.paths.videos_dir}")
        logger.info(f"Stream directory: {config.paths.stream_dir}")

        # Setup buttons
        logger.info("Configuring buttons...")
        buttons = setup_buttons()

        logger.info("System ready. Updating display...")

        # Main loop
        while True:
            # Check disk space during recording
            if recording_active and not check_disk_space():
                logger.warning("Disk full! Auto-stopping recording...")
                stop_recording()
                last_button_pressed = "STOPPED: Disk full!"

            update_display()
            time.sleep(config.display.update_interval)

    except KeyboardInterrupt:
        logger.info("Terminating program (CTRL+C)...")
    except Exception as e:
        logger.exception(f"Unexpected error: {e}")
    finally:
        logger.info("Performing cleanup...")

        # Stop active recording
        if recording_active:
            logger.info("Stopping active video recording...")
            try:
                stop_recording()
                logger.info("Video recording stopped")
            except Exception as e:
                logger.warning(f"Video recording stop error: {e}")

        # Stop active streaming
        if streaming_active:
            logger.info("Stopping active streaming...")
            try:
                stop_streaming()
                logger.info("Streaming stopped")
            except Exception as e:
                logger.warning(f"Streaming stop error: {e}")

        # Close buttons
        if buttons:
            logger.info("Closing GPIO buttons...")
            try:
                for button in buttons:
                    button.close()
                logger.info("Buttons closed")
            except Exception as e:
                logger.warning(f"Button close error: {e}")

        # Clear and close E-Paper display
        if epd:
            logger.info("Clearing E-Paper display...")
            try:
                epd.init()
                epd.Clear()
                logger.info("Display cleared")
            except Exception as e:
                logger.warning(f"Display clear error: {e}")

            try:
                epd_module.epdconfig.module_exit()
                logger.info("SPI and GPIO connections closed")
            except Exception as e:
                logger.warning(f"Connection close error: {e}")

        logger.info("Program terminated cleanly.")


if __name__ == '__main__':
    main()
