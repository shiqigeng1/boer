# Public manual evidence: HMP60 + CR1000 environmental monitor

This is a public, low-voltage monitoring example, not an organizer case or an installation authorization. The drawing is schematic; it does not replace the manufacturer’s wiring procedure or safety instructions.

## Sources and exact excerpts

### HMP60 — sensor and logger terminals

Campbell Scientific, *HMP60 Temperature and Relative Humidity Probe Instruction Manual*, Revision 9/17.
URL: https://s.campbellsci.com/documents/ca/manuals/hmp60_man.pdf

- Section 6: the probe contains a platinum resistance temperature detector and a capacitive relative-humidity sensor, is suitable for long-term unattended monitoring, accepts 5–28 Vdc, and has a 0–1 Vdc output signal range.
- Table 7-1, “Wire Color, Function, and Datalogger Connection”: Black = temperature signal to a single-ended analog input; White = relative-humidity signal to a single-ended analog input; Blue = power ground and signal reference to G; Brown = power to 12V; Clear = EMF shield to analog ground.
- Appendix B, CRBasic Example B-1, explicit CR1000 wiring: Black temperature signal → SE1; White relative humidity signal → SE2; Brown power → 12V; Blue signal & power reference → G; Clear shield → ground symbol. The same example measures every 5 seconds and stores average temperature and sampled RH every 60 minutes.

### CR1000 — acquisition, power, and recording link

Campbell Scientific, *CR1000 Measurement and Control System*, Revision 5/13.
URL: https://s.campbellsci.com/documents/br/manuals/cr1000.pdf

- Section 5.1.3.1: SE1–SE16 are single-ended analog voltage inputs; hard-wired measurements require a sensor connection and a program to measure, process, and store the measurement.
- Section 5.1.3.4.1: POWER IN is the only terminal used to input external power; other 12V terminals and SW-12 are outputs.
- Section 5.1.3.4.2: 12V and associated G terminals supply power to sensors and peripherals.
- Section 5.1.3.3: G terminals are power returns; separate analog-ground terminals are references for single-ended inputs and sensor shields.
- Section 5.1.3.5: the 9-pin RS-232 DCE port communicates with a PC through the supplied serial cable.
- Appendix C.2.1: a standard DB9-to-DB9 cable can connect a computer DTE device to the CR1000 DCE device; pin 2 transmits, pin 3 receives, and pin 5 is ground. This drawing names the DB9 interface rather than inventing a PC-side pinout.

## Independent port-to-port connection table (written before layout)

| ID | Source node.port | Target node.port | Wire / interface | Flow kind and drawn direction | Manual locator |
|---|---|---|---|---|---|
| P1 | dc_supply.positive | cr1000.power_in | External supply + to POWER IN | `energy`, supply → logger | CR1000 §5.1.3.4.1 |
| P2 | cr1000.power_return | dc_supply.return | POWER IN G / supply return pair | `energy`, nondirectional reference line | CR1000 §§5.1.3.3–5.1.3.4 |
| P3 | cr1000.sensor_12v | hmp60.brown_power | Brown, 12 V sensor supply | `energy`, logger → probe | HMP60 Table 7-1; Appendix B |
| P4 | hmp60.blue_reference | cr1000.sensor_ground | Blue, power ground and signal reference | `energy`, nondirectional reference line; not a measurement channel | HMP60 Table 7-1; CR1000 §5.1.3.3 |
| P5 | hmp60.clear_shield | cr1000.shield_ground | Clear, EMF shield to analog ground | `association`, nondirectional; not power or measurement data | HMP60 Table 7-1; CR1000 §5.1.3.3 |
| P6 | hmp60.black_temperature | cr1000.se1 | Black, 0–1 V temperature signal | `information`, probe → SE1 | HMP60 Appendix B; CR1000 §5.1.3.1 |
| P7 | hmp60.white_humidity | cr1000.se2 | White, 0–1 V relative-humidity signal | `information`, probe → SE2 | HMP60 Appendix B; CR1000 §5.1.3.1 |
| P8 | cr1000.rs232 | pc_recorder.rs232 | Standard DB9 RS-232 cable | `information`, bidirectional configuration/data retrieval; measurement path proceeds toward PC | CR1000 §5.1.3.5; Appendix C.2.1 |

## Reader audit questions

1. Does every orange long-dashed line terminate only at a power/return port, never SE1, SE2, or RS-232?
2. Do the black temperature and white RH signals begin at the probe and end at SE1 and SE2 respectively, then continue through the CR1000 RS-232 interface to the PC?
3. Are the blue reference and clear shield visually distinct from both power delivery and measurement data?
4. After the probe is moved, do P1–P8 still name the same ports and directions, with no dangling connector or crossing interpreted as a junction?

## Scope limits

The figure encodes documented connectivity and measurement/data direction only. It does not calculate sensor calibration, power budget, RS-232 cable pin mapping at the PC, weather-station safety, or measurement values. Ground and shield lines are nondirectional associations in this schematic; no arrow is intended to imply a measurement signal on those lines.
