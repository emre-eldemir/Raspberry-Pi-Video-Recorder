#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Configuration module for Raspberry Pi Video Recorder.

This module provides centralized configuration management with:
- Auto-detection of paths based on current user
- Environment variable overrides
- Sensible defaults for all settings
"""

import os
from pathlib import Path
from dataclasses import dataclass, field
from typing import Optional


def get_base_directory() -> Path:
    """
    Auto-detect the base directory for the recorder.

    Priority:
    1. RECORDER_BASE_DIR environment variable
    2. Directory containing this config file
    3. Current user's home directory + /recorder
    """
    env_dir = os.environ.get('RECORDER_BASE_DIR')
    if env_dir:
        return Path(env_dir)

    # Use the directory where config.py is located
    config_dir = Path(__file__).parent.resolve()
    if config_dir.exists():
        return config_dir

    # Fallback to user home directory
    return Path.home() / 'recorder'


@dataclass
class PathConfig:
    """File and directory path configuration."""
    base_dir: Path = field(default_factory=get_base_directory)
    videos_subdir: str = "videos"
    stream_subdir: str = "stream"
    logs_subdir: str = "logs"

    @property
    def videos_dir(self) -> Path:
        return self.base_dir / self.videos_subdir

    @property
    def stream_dir(self) -> Path:
        return self.base_dir / self.stream_subdir

    @property
    def logs_dir(self) -> Path:
        return self.base_dir / self.logs_subdir

    def ensure_directories(self) -> None:
        """Create all required directories if they don't exist."""
        self.videos_dir.mkdir(parents=True, exist_ok=True)
        self.stream_dir.mkdir(parents=True, exist_ok=True)
        self.logs_dir.mkdir(parents=True, exist_ok=True)


@dataclass
class CaptureConfig:
    """Video capture device configuration."""
    device: str = "/dev/video0"
    input_format: str = "mjpeg"


@dataclass
class RecordingConfig:
    """Video recording settings."""
    width: int = 1920
    height: int = 1080
    fps: int = 30
    codec: str = "libx264"
    preset: str = "ultrafast"
    crf: int = 23  # Quality (0-51, lower = better quality)

    @property
    def resolution(self) -> str:
        return f"{self.width}x{self.height}"


@dataclass
class StreamingConfig:
    """Live streaming settings."""
    width: int = 1280
    height: int = 720
    fps: int = 15
    codec: str = "libx264"
    preset: str = "ultrafast"
    port: int = 8080
    hls_time: int = 1  # Segment duration in seconds
    hls_list_size: int = 3  # Number of segments to keep

    # Pinned hls.js version for security (avoid using @latest from CDN)
    hls_js_version: str = "1.5.7"

    @property
    def resolution(self) -> str:
        return f"{self.width}x{self.height}"

    @property
    def hls_js_url(self) -> str:
        """Return pinned version URL for hls.js library."""
        return f"https://cdn.jsdelivr.net/npm/hls.js@{self.hls_js_version}/dist/hls.min.js"


@dataclass
class GPIOConfig:
    """GPIO pin configuration for buttons."""
    key1_pin: int = 5
    key2_pin: int = 6
    key3_pin: int = 13
    key4_pin: int = 19
    bounce_time: float = 0.1  # Button debounce time in seconds


@dataclass
class DisplayConfig:
    """E-Paper display configuration."""
    update_interval: int = 60  # Seconds between display updates
    font_path: str = "/usr/share/fonts/truetype/dejavu"
    font_large_size: int = 14
    font_medium_size: int = 12
    font_small_size: int = 10


@dataclass
class SystemConfig:
    """System monitoring configuration."""
    disk_threshold_percent: int = 20  # Minimum free disk space percentage
    cpu_sample_interval: float = 0.1  # CPU usage sampling interval
    process_timeout: int = 5  # Timeout for process termination in seconds
    stream_startup_delay: float = 2.0  # Delay before checking stream status


@dataclass
class NetworkConfig:
    """Network configuration."""
    # IP detection method: 'socket' (connect to external) or 'interface' (local only)
    ip_detection_method: str = "socket"
    # External host for socket-based IP detection (only used if method is 'socket')
    ip_detection_host: str = "8.8.8.8"
    ip_detection_port: int = 80


@dataclass
class LoggingConfig:
    """Logging configuration."""
    level: str = "INFO"  # DEBUG, INFO, WARNING, ERROR, CRITICAL
    format: str = "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
    date_format: str = "%Y-%m-%d %H:%M:%S"
    log_to_file: bool = True
    log_filename: str = "recorder.log"
    max_log_size_mb: int = 10
    backup_count: int = 3


@dataclass
class Config:
    """Main configuration class containing all settings."""
    paths: PathConfig = field(default_factory=PathConfig)
    capture: CaptureConfig = field(default_factory=CaptureConfig)
    recording: RecordingConfig = field(default_factory=RecordingConfig)
    streaming: StreamingConfig = field(default_factory=StreamingConfig)
    gpio: GPIOConfig = field(default_factory=GPIOConfig)
    display: DisplayConfig = field(default_factory=DisplayConfig)
    system: SystemConfig = field(default_factory=SystemConfig)
    network: NetworkConfig = field(default_factory=NetworkConfig)
    logging: LoggingConfig = field(default_factory=LoggingConfig)

    def __post_init__(self) -> None:
        """Initialize configuration and create directories."""
        self.paths.ensure_directories()


# Global configuration instance
# Can be overridden by creating a new Config() with custom values
config = Config()


# Convenience exports for backward compatibility
CAPTURE_DEVICE = config.capture.device
RECORDING_DIR = config.paths.videos_dir
STREAM_DIR = config.paths.stream_dir
STREAM_PORT = config.streaming.port

# GPIO pins
KEY1_PIN = config.gpio.key1_pin
KEY2_PIN = config.gpio.key2_pin
KEY3_PIN = config.gpio.key3_pin
KEY4_PIN = config.gpio.key4_pin
