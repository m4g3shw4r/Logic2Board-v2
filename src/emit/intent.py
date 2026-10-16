"""Deterministic Text-to-POR Intent Parser.

Translates plain engineering text descriptions into validated multi-block SystemPOR specifications.
"""
from __future__ import annotations

import re
from typing import Any

from src.emit.por import (
    McuBlockSpec,
    PeripheralBlockSpec,
    PowerRailSpec,
    SystemPOR,
    validate_system_por,
)


def _format_rail_name(vout_v: float) -> str:
    """Format output voltage into standard rail name like 3V3, 5V, 1V8, 12V."""
    if vout_v.is_integer():
        return f"{int(vout_v)}V"
    s = f"{vout_v:g}"
    if "." in s:
        parts = s.split(".")
        return f"{parts[0]}V{parts[1]}"
    return f"{s}V"


def parse_text_to_por(
    text: str,
    project_name: str = "custom_board",
    author: str = "L2B",
    target_fab: str | None = None,
    board_size_mm: tuple[float, float] | None = None,
) -> SystemPOR:
    """Parse plain engineering text description into a validated SystemPOR.

    Examples:
        '12V to 3.3V 1.5A buck converter powering an STM32 MCU with an I2C BME280 sensor and UART debug header for JLCPCB'
        '5V -> 3.3V 500mA ldo with ESP32'
        'vin=9V vout=5V iout=1A boost 60x40mm'
    """
    clean_text = text.strip()
    lower_text = clean_text.lower()

    # -------------------------------------------------------------------------
    # 1. Voltage & Current Parsing
    # -------------------------------------------------------------------------
    vin_v: float | None = None
    vout_v: float | None = None
    max_current_a: float | None = None

    # Try explicit key-value pairs: vin=12V, vout=3.3V, iout=1.5A
    m_vin = re.search(r"\bvin\s*[=:]\s*([0-9]+(?:\.[0-9]+)?)\s*v?\b", lower_text)
    if m_vin:
        vin_v = float(m_vin.group(1))

    m_vout = re.search(r"\bvout\s*[=:]\s*([0-9]+(?:\.[0-9]+)?)\s*v?\b", lower_text)
    if m_vout:
        vout_v = float(m_vout.group(1))

    m_iout = re.search(r"\b(?:iout|imax|current)\s*[=:]\s*([0-9]+(?:\.[0-9]+)?)\s*(m?a)\b", lower_text)
    if m_iout:
        val = float(m_iout.group(1))
        unit = m_iout.group(2)
        max_current_a = val / 1000.0 if unit == "ma" else val

    # Try natural phrases: "12V to 3.3V", "12V -> 3.3V", "5V - 3.3V", "12V into 3.3V"
    if vin_v is None or vout_v is None:
        m_conv = re.search(
            r"\b([0-9]+(?:\.[0-9]+)?)\s*v\s*(?:to|->|-->|into|-)\s*([0-9]+(?:\.[0-9]+)?)\s*v\b",
            lower_text,
        )
        if m_conv:
            if vin_v is None:
                vin_v = float(m_conv.group(1))
            if vout_v is None:
                vout_v = float(m_conv.group(2))

    # Parse current if still missing: "at 1.5A", "1.5A", "@ 500mA", "500mA"
    if max_current_a is None:
        m_curr = re.search(r"(?:at|@|\b)\s*([0-9]+(?:\.[0-9]+)?)\s*(ma|a)\b", lower_text)
        if m_curr:
            val = float(m_curr.group(1))
            unit = m_curr.group(2)
            max_current_a = val / 1000.0 if unit == "ma" else val

    # Defaults
    if vin_v is None:
        vin_v = 12.0
    if vout_v is None:
        vout_v = 3.3
    if max_current_a is None:
        max_current_a = 1.0

    # Topology detection
    explicit_topology: str | None = None
    if re.search(r"\bldo\b", lower_text):
        explicit_topology = "ldo"
    elif re.search(r"\bboost\b", lower_text):
        explicit_topology = "boost"
    elif re.search(r"\bbuck[-_ ]boost\b", lower_text):
        explicit_topology = "buck_boost"
    elif re.search(r"\bflyback\b", lower_text):
        explicit_topology = "flyback"
    elif re.search(r"\bbuck\b", lower_text):
        explicit_topology = "buck"

    if explicit_topology:
        topology = explicit_topology
    else:
        # Heuristic auto-selection
        if vout_v > vin_v:
            topology = "boost"
        elif vin_v > vout_v and ((vin_v - vout_v) * max_current_a <= 0.4):
            topology = "ldo"
        else:
            topology = "buck"

    rail_name = _format_rail_name(vout_v)
    rail = PowerRailSpec(
        name=rail_name,
        vin_v=vin_v,
        vout_v=vout_v,
        max_current_a=max_current_a,
        topology=topology,
    )

    # -------------------------------------------------------------------------
    # 2. MCU Core Detection
    # -------------------------------------------------------------------------
    mcu: McuBlockSpec | None = None
    mcu_patterns = [
        (r"\bstm32(?:[a-z0-9]+)?\b", "STM32F103C8T6"),
        (r"\besp32(?:[a-z0-9_-]+)?\b", "ESP32-WROOM-32"),
        (r"\brp2040\b", "RP2040"),
        (r"\batmega(?:328[a-z]*|168[a-z]*)?\b", "ATmega328P"),
        (r"\bsamd21(?:[a-z0-9]+)?\b", "ATSAMD21G18A"),
        (r"\bnrf52(?:[a-z0-9]+)?\b", "nRF52832"),
        (r"\bpic16(?:[a-z0-9]+)?\b", "PIC16F877A"),
        (r"\b(?:mcu|microcontroller|processor|controller)\b", "STM32F103C8T6"),
    ]

    for pat, default_mpn in mcu_patterns:
        m = re.search(pat, lower_text)
        if m:
            matched_str = m.group(0).upper()
            mpn = default_mpn
            if "STM32" in matched_str and len(matched_str) > 5:
                mpn = matched_str
            elif "ESP32" in matched_str and len(matched_str) > 5:
                mpn = matched_str
            mcu = McuBlockSpec(
                ref="U_MCU",
                mpn=mpn,
                package="SOIC-8",
                vcc_rail=rail_name,
                current_draw_a=0.15,
            )
            break

    # -------------------------------------------------------------------------
    # 3. Peripheral & Interface Detection
    # -------------------------------------------------------------------------
    peripherals: list[PeripheralBlockSpec] = []

    # I2C peripherals
    i2c_match = re.search(r"\b(?:i2c|bme280|bmp280|mpu6050|ads1115|oled|rtc|eeprom|sensor)\b", lower_text)
    if i2c_match:
        sens_name = "I2C_Sensor"
        matched_kw = i2c_match.group(0).upper()
        if matched_kw in ["BME280", "BMP280", "MPU6050", "ADS1115", "OLED", "RTC", "EEPROM"]:
            sens_name = matched_kw
        peripherals.append(
            PeripheralBlockSpec(
                ref="U_SENS",
                name=sens_name,
                interface="I2C",
                package="SOT-23-6",
                vcc_rail=rail_name,
                current_draw_a=0.02,
                connections={"SDA": "I2C_SDA", "SCL": "I2C_SCL"},
            )
        )

    # UART peripherals (with enforced TX->RX crossover)
    uart_match = re.search(r"\b(?:uart|serial|ftdi|cp2102|ch340|debug|gps)\b", lower_text)
    if uart_match:
        uart_name = "UART_Debug"
        matched_kw = uart_match.group(0).upper()
        if matched_kw in ["FTDI", "CP2102", "CH340", "GPS"]:
            uart_name = matched_kw
        peripherals.append(
            PeripheralBlockSpec(
                ref="U_UART",
                name=uart_name,
                interface="UART",
                package="SOT-23-6",
                vcc_rail=rail_name,
                current_draw_a=0.03,
                connections={"TX": "MCU_RX", "RX": "MCU_TX"},
            )
        )

    # SPI peripherals
    spi_match = re.search(r"\b(?:spi|flash|w25q[0-9]*|sdcard|sd_card|lora|display)\b", lower_text)
    if spi_match:
        spi_name = "SPI_Flash"
        matched_kw = spi_match.group(0).upper()
        if "W25Q" in matched_kw:
            spi_name = matched_kw
        elif matched_kw in ["LORA", "SDCARD"]:
            spi_name = matched_kw
        peripherals.append(
            PeripheralBlockSpec(
                ref="U_SPI",
                name=spi_name,
                interface="SPI",
                package="SOIC-8",
                vcc_rail=rail_name,
                current_draw_a=0.04,
                connections={"MOSI": "SPI_MOSI", "MISO": "SPI_MISO", "SCK": "SPI_SCK"},
            )
        )

    # -------------------------------------------------------------------------
    # 4. Fab & Board Size Detection
    # -------------------------------------------------------------------------
    detected_fab = "jlcpcb"
    for fab in ["jlcpcb", "pcbway", "oshpark", "aisler", "seeed", "macrofab"]:
        if re.search(rf"\b{fab}\b", lower_text):
            detected_fab = fab
            break
    final_fab = target_fab if target_fab is not None else detected_fab

    # Board size detection
    final_size: tuple[float, float]
    if board_size_mm is not None:
        final_size = board_size_mm
    else:
        m_size = re.search(r"\b([0-9]+(?:\.[0-9]+)?)\s*[xX*]\s*([0-9]+(?:\.[0-9]+)?)\s*(?:mm)?\b", clean_text)
        if m_size:
            final_size = (float(m_size.group(1)), float(m_size.group(2)))
        else:
            if mcu is not None or len(peripherals) > 0:
                final_size = (65.0, 45.0)
            else:
                final_size = (50.0, 35.0)

    # Ensure total current budget headroom passes
    # If mcu + peripherals draw exceeds 80% of max_current_a, increase rail current
    total_draw = (mcu.current_draw_a if mcu else 0.0) + sum(p.current_draw_a for p in peripherals)
    if total_draw > rail.max_current_a * 0.8:
        rail.max_current_a = round(total_draw / 0.7, 2)

    sanitized_name = re.sub(r"[^A-Za-z0-9_]+", "_", project_name.strip()).strip("_")
    if not sanitized_name:
        sanitized_name = "custom_board"

    por = SystemPOR(
        project_name=sanitized_name,
        author=author,
        board_size_mm=final_size,
        target_fab=final_fab,
        rails=[rail],
        mcu=mcu,
        peripherals=peripherals,
        inject_i2c_pullups=True,
    )

    errs = validate_system_por(por)
    if errs:
        raise ValueError(f"Generated POR failed validation: {'; '.join(errs)}")

    return por
