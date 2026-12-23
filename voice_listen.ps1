# Krishna microphone listener. Uses Windows built-in speech recognition (no install needed).
# Prints one line per recognized phrase:  REC|<text>
$ErrorActionPreference = "Stop"

try {
  Add-Type -AssemblyName System.Speech
  $engine = $null
  try {
    $engine = New-Object System.Speech.Recognition.SpeechRecognitionEngine([System.Globalization.CultureInfo]::GetCultureInfo("en-US"))
  } catch {
    $engine = $null
  }
  if ($null -eq $engine) {
    $engine = New-Object System.Speech.Recognition.SpeechRecognitionEngine
  }
  $engine.LoadGrammar((New-Object System.Speech.Recognition.DictationGrammar))
  $engine.InitialSilenceTimeout = [TimeSpan]::FromSeconds(5)
  $engine.SetInputToDefaultAudioDevice()
  [Console]::Out.WriteLine("READY|listening")
  [Console]::Out.Flush()
  while ($true) {
    $result = $engine.Recognize([TimeSpan]::FromSeconds(30))
    if ($null -ne $result -and $result.Text) {
      [Console]::Out.WriteLine("REC|" + $result.Text)
      [Console]::Out.Flush()
    }
  }
} catch {
  [Console]::Error.WriteLine($_.Exception.Message)
  exit 1
}
