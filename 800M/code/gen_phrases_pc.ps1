Add-Type -AssemblyName System.Speech
$out = "E:\2026socchina\800M\code\cached"
New-Item -ItemType Directory -Force -Path $out | Out-Null

$phrases = @{
    "zai_na" = "在呢，请说"
    "hao_de_kai_deng" = "好的，开灯五秒"
    "kai_shi_shan_shuo" = "开始闪烁"
    "mei_ting_qing" = "没听清"
    "ready" = "语音助手就绪"
}

foreach ($k in $phrases.Keys) {
    $synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
    # Try Chinese voice
    $voices = $synth.GetInstalledVoices() | Where-Object { $_.VoiceInfo.Culture.Name -match 'zh' }
    if ($voices) { $synth.SelectVoice($voices[0].VoiceInfo.Name) }
    $synth.Rate = -2
    $stream = New-Object System.IO.MemoryStream
    $synth.SetOutputToWaveFile("$out\$k.wav", (New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(8000, 'SixteenBit', 'Mono')))
    $synth.Speak($phrases[$k])
    $synth.Dispose()
    $size = (Get-Item "$out\$k.wav").Length
    Write-Output "$k.wav -> $size bytes ($($phrases[$k]))"
}
Write-Output "DONE"
