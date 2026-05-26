# TASK-017 Repository EC200U Materials Check

## Goal
Check whether the current repository contains EC200U reference materials.

## Result
- EC200U materials exist under `D:\code\quactel\EC200U-CN`.
- The most relevant files for the current reset/power issue are:
  - `EC200U-CN\Quectel_EC200U系列_硬件设计手册_V1.5.pdf`
  - `EC200U-CN\Quectel_EC200U系列_硬件设计手册_V1.4.pdf`
  - `EC200U-CN\Quectel_LTE_Standard(U)系列_AT命令手册_V1.1.pdf`
  - `EC200U-CN\Quectel_EC200U系列_LTE_Standard_模块产品规格书_V1.8.pdf`
  - `EC200U-CN\Quectel_EC200GEC200U_Series_Compatible_Design_V1.0.pdf`
  - `EC200U-CN\Quectel_EC200U系列EG912U-GL_GNSS_应用指导_V1.2.pdf`
- Repository also has `ec200u-test-context.md`, which records previous assumed device context:
  - module: `EC200U_CNLA`
  - firmware: `EC200UCNLAAR03A09M08`
  - AT port: `COM7`
  - REPL port: `COM6`
  - baudrate: `115200`

## Verification Commands
```powershell
Get-ChildItem -LiteralPath EC200U-CN -Force
Get-ChildItem -LiteralPath EC200U-CN -Filter *.pdf | Select-Object Name,Length
Get-Content -Path ec200u-test-context.md -TotalCount 120
where.exe pdftotext
```

## Verification Notes
- `pdftotext` is not installed, so PDF internal keyword search was not performed in this turn.
- Next step for reset wiring should use the EC200U hardware design manual V1.5 and search manually for `PWRKEY`, `RESET_N`, `VBAT`, power-on/off timing, and reset circuit recommendations.
