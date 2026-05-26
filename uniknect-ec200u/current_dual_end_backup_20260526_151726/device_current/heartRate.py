"""
Optical Heart Rate Detection (PBA Algorithm)
By: Nathan Seidle, SparkFun Electronics (October 2nd, 2016)

MicroPython port of SparkFun's heartRate.cpp. This version keeps the C-style
int16/int32 wrapping behavior because the filter depends on those widths.
"""

IR_AC_Max = 20
IR_AC_Min = -20

IR_AC_Signal_Current = 0
IR_AC_Signal_Previous = 0
IR_AC_Signal_min = 0
IR_AC_Signal_max = 0
IR_Average_Estimated = 0

positiveEdge = 0
negativeEdge = 0
ir_avg_reg = 0

cbuf = [0] * 32
offset = 0

FIRCoeffs = [172, 321, 579, 927, 1360, 1858, 2390, 2916, 3391, 3768, 4012, 4096]


def _int32(v):
    v = v & 0xFFFFFFFF
    if v >= 0x80000000:
        v -= 0x100000000
    return v


def _int16(v):
    v = v & 0xFFFF
    if v >= 0x8000:
        v -= 0x10000
    return v


def mul16(x, y):
    return _int16(x) * _int16(y)


def averageDCEstimator(x):
    global ir_avg_reg
    ir_avg_reg = _int32(ir_avg_reg + _int32((_int32(x << 15) - ir_avg_reg) >> 4))
    return _int16(ir_avg_reg >> 15)


def lowPassFIRFilter(din):
    global offset
    cbuf[offset] = din

    z = mul16(FIRCoeffs[11], cbuf[(offset - 11) & 0x1F])
    for i in range(11):
        z += mul16(FIRCoeffs[i], cbuf[(offset - i) & 0x1F] + cbuf[(offset - 22 + i) & 0x1F])

    offset = (offset + 1) % 32
    return _int16(z >> 15)


def checkForBeat(sample):
    global IR_AC_Max, IR_AC_Min
    global IR_AC_Signal_Current, IR_AC_Signal_Previous
    global IR_AC_Signal_min, IR_AC_Signal_max
    global IR_Average_Estimated
    global positiveEdge, negativeEdge

    beatDetected = False
    IR_AC_Signal_Previous = IR_AC_Signal_Current

    IR_Average_Estimated = averageDCEstimator(sample)
    IR_AC_Signal_Current = lowPassFIRFilter(sample - IR_Average_Estimated)

    if (IR_AC_Signal_Previous < 0) and (IR_AC_Signal_Current >= 0):
        IR_AC_Max = IR_AC_Signal_max
        IR_AC_Min = IR_AC_Signal_min

        positiveEdge = 1
        negativeEdge = 0
        IR_AC_Signal_max = 0

        if (IR_AC_Max - IR_AC_Min) > 20 and (IR_AC_Max - IR_AC_Min) < 1000:
            beatDetected = True

    if (IR_AC_Signal_Previous > 0) and (IR_AC_Signal_Current <= 0):
        positiveEdge = 0
        negativeEdge = 1
        IR_AC_Signal_min = 0

    if positiveEdge and (IR_AC_Signal_Current > IR_AC_Signal_Previous):
        IR_AC_Signal_max = IR_AC_Signal_Current

    if negativeEdge and (IR_AC_Signal_Current < IR_AC_Signal_Previous):
        IR_AC_Signal_min = IR_AC_Signal_Current

    return beatDetected


check_for_beat = checkForBeat
