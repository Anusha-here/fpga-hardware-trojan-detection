# FPGA-Based Hardware Trojan Detection and Isolation Framework for Industrial Applications

**An FPGA-based runtime security demonstrator using Verilog HDL, Tang Nano 20K, and Python.**

## Project Overview

This project implements an FPGA-based security monitoring system designed to detect and isolate hardware Trojan-induced unsafe behavior in a textile winding controller.

The system uses an independent runtime safety monitor to detect abnormal controller behavior and enforce safe PWM output isolation.

A Python-based dashboard communicates with the FPGA through UART, providing real-time monitoring, fault visualization, incident logging, and email notifications.

## Key Features

- **Hardware Trojan Detection:** Detects injected STOP-response and unsafe-speed Trojan behavior.
- **Runtime Safety Monitoring:** Independently monitors controller behavior and identifies safety violations.
- **PWM Output Isolation:** Blocks unsafe PWM output when a fault is detected.
- **Autonomous Attack Scenarios:** Automatically triggers selected Trojan behavior after a 3-second delay.
- **UART Communication:** Enables bidirectional communication between the FPGA and Python dashboard.
- **Real-Time Dashboard:** Displays RPM commands, operating modes, system status, and fault events.
- **Email Notifications:** Supports Gmail SMTP-based fault notifications.

## System Architecture

The project consists of two major components:

### 1. FPGA Hardware Implementation

Implemented using Verilog HDL on the Sipeed Tang Nano 20K FPGA board.

Main modules include:

- Winder Controller
- Command Decoder
- Runtime Safety Monitor
- Output Isolation
- UART Receiver
- UART Transmitter
- UART Status Sender

The FPGA handles controller operation, Trojan behavior, fault detection, PWM isolation, and telemetry generation.

### 2. Python Monitoring Dashboard

Developed using Python, Flask, and PySerial.

Dashboard functionality includes:

- RPM and speed-limit configuration
- START, STOP, and RESET controls
- Live system status monitoring
- Attack status visualization
- Fault event logging
- Incident history and notification inbox
- Optional Gmail email alerts

The dashboard displays FPGA-reported faults; fault detection itself is performed by the FPGA.

## Autonomous Trojan Scenarios

The system demonstrates three operating scenarios:

| Scenario | Description |
|---|---|
| Normal Winding | Controller operates without Trojan activation |
| Unsafe-Speed Trojan | Injected behavior forces the speed command to 3000 RPM |
| STOP-Response Trojan | Infected controller ignores an emergency stop request |

Both attack scenarios are triggered automatically after a 3-second delay following START.

### Fault Detection and Isolation

**Unsafe-Speed Trojan:**
- Detects when the speed command exceeds the configured RPM limit.
- Latches fault code 2.
- Isolates the unsafe PWM output.

**STOP-Response Trojan:**
- Detects when the infected controller ignores an emergency stop request.
- Monitors the configured stop-response deadline (100 ms at 27 MHz).
- Latches fault code 1 and isolates the PWM output.

### Recovery Mechanism

The system supports recovery through the dashboard RESET / CLEAR FAULT control or physical S1 reset input.

## Hardware and Software Requirements

| Component | Specification |
|---|---|
| FPGA Board | Sipeed Tang Nano 20K |
| Clock Frequency | 27 MHz |
| HDL | Verilog HDL |
| FPGA Design Tool | Gowin EDA |
| Dashboard | Python + Flask |
| Serial Communication | PySerial |
| UART Baud Rate | 115200 |
| Serial Configuration | 8-N-1 |
| Operating System | Windows |

## UART Communication

**Dashboard to FPGA:** 10-byte command packet.

`A5 CMD RPM_H RPM_L LIMIT_H LIMIT_L TROJAN PASS_H PASS_L CHECKSUM`

- CMD: APPLY, START, STOP, RESET
- TROJAN: Disabled, STOP-response, Unsafe-speed
- Passcode: 4826
- Checksum: XOR of bytes 1 through 8

**FPGA to Dashboard:** Eight comma-separated fields followed by CRLF.

`mode,running,fault,fault_code,raw_pwm,safe_pwm,attack_armed,attack_active`

This telemetry provides the dashboard with operating state, fault information, and PWM status.

## Repository Structure

```text
fpga-hardware-trojan-detection/
│
├── RTL/
├── Constraints/
├── Dashboard/
├── Documentation/
└── README.md
```

## Setup and Execution

### 1. Install Python Dependencies

Open Command Prompt in the project Dashboard folder and execute:

```bash
py -m pip install -r requirements.txt
```

### 2. FPGA Configuration

1. Open the project in Gowin EDA.
2. Add the required Verilog source files.
3. Set `textile_board_top` as the top module.
4. Load the Tang Nano 20K constraint file.
5. Select the known-good FPGA device/package configuration.
6. Run synthesis and place-and-route.
7. Generate the bitstream and program the FPGA.

### 3. Launch the Dashboard

Run:

```bash
py textile_dashboard.py
```

Alternatively, execute:

```bash
run_dashboard.bat
```

Open the dashboard in your browser:

`http://127.0.0.1:5000`

### 4. Hardware Testing

Recommended testing sequence:

1. Test normal winding and verify UART telemetry.
2. Test the automatic unsafe-speed Trojan.
3. Verify speed-limit violation and PWM isolation.
4. Reset the system.
5. Test the automatic STOP-response Trojan.
6. Verify stop-response violation and PWM isolation.
7. Reset and recover the system.

## Engineering Limitations

- RPM represents a digital command value, not measured motor speed.
- No physical encoder, tachometer, yarn-tension sensor, or motor driver is connected.
- The winding animation is a dashboard visualization driven by FPGA-reported system status.
- FPGA PWM is a logic-level prototype output, not a physical motor-control interface.
- The system is a research demonstrator and is not a certified industrial safety controller.
- Physical hardware validation and synthesis results should be documented separately from simulation results.

## Future Scope

- Integration with physical motor-control hardware.
- Real-time RPM measurement using encoder feedback.
- Additional hardware Trojan detection scenarios.
- Enhanced monitoring and industrial communication interfaces.
- Extended verification and hardware validation.

## Technologies Used

**Verilog HDL | FPGA | Tang Nano 20K | Gowin EDA | Python | Flask | UART | PySerial | Digital Design | Hardware Security**

## Author

**Anusha G**
**Varsha B**
**Akanksha T**

Electronics and Communication Engineering  
LinkedIn: https://linkedin.com/in/anushagopal
