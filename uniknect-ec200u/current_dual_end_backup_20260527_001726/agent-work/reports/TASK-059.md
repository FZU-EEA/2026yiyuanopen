# TASK-059 Report

## Goal

Verify whether GPIO4 is the FCM360W development board user button S2 based on local PDF documents.

## Files Checked

- `D:\code\quactel\FCM360W\FCM360X系列开发板产品规格及用户指导.pdf`
- `D:\code\quactel\FCM360W\Quectel_FCM360W_TE-B_User_Guide_V1.0.pdf`

## Findings

- The Chinese EVB guide text extraction shows:
  - Page 3: `J1` pin 9 is `GPIO4`, described as general input/output.
  - Page 4: `J2` pin 10 is `RESET`, described as hardware reset, internal pull-up to 3.3 V, active low.
- The TE-B user guide text extraction shows:
  - `S0201` is the reset button.
  - `D0401` is the module GPIO4 status indicator.
  - `J0206` pin 1 is connected directly to GPIO4.

## Conclusion

The checked documents do not confirm that GPIO4 is a user button S2.

Based on the extracted text, GPIO4 is documented as an exposed GPIO / status LED signal, while the documented button `S0201` is reset. If the physical board has a non-reset button labeled `S2`, its GPIO is not confirmed by the extracted text from these PDFs.

User later provided the board-level correction: S2 is connected to GPIO24. Current implementation should use GPIO24 for the FCM360W button-send test.

## Practical Next Step

Run a GPIO polling test on FCM360W and press S2 while observing which GPIO changes. Candidate GPIOs should include at least the exposed GPIOs from the EVB document:

- `4`, `14`, `15`, `16`, `20`, `21`, `22`, `23`, `24`, `25`

Do not assume S2 is GPIO4 until this test confirms it.
