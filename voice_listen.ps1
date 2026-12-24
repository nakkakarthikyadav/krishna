# Krishna microphone listener. Uses Windows built-in speech recognition (no install needed).
# Prints one line per recognized phrase:  REC|<text>
# Prints READY|<recognizer name> once the microphone is open.
$ErrorActionPreference = "Stop"

try {
  Add-Type -AssemblyName System.Speech
  $installed = [System.Speech.Recognition.SpeechRecognitionEngine]::InstalledRecognizers()
  if ($null -eq $installed -or $installed.Count -eq 0) {
    [Console]::Error.WriteLine("No Windows speech recognizer is installed. Open Settings > Time and language > Speech and add your language.")
    exit 1
  }
  # Pick the recognizer that matches the Windows language, then any English one, then the first one.
  $ui = [System.Globalization.CultureInfo]::CurrentUICulture
  $pick = $installed | Where-Object { $_.Culture.Name -eq $ui.Name } | Select-Object -First 1
  if (-not $pick) { $pick = $installed | Where-Object { $_.Culture.Name -like "en-*" } | Select-Object -First 1 }
  if (-not $pick) { $pick = $installed | Select-Object -First 1 }
  $engine = New-Object System.Speech.Recognition.SpeechRecognitionEngine -ArgumentList $pick
  $engine.LoadGrammar((New-Object System.Speech.Recognition.DictationGrammar))
  $engine.InitialSilenceTimeout = [TimeSpan]::FromSeconds(5)
  $engine.BabbleTimeout = [TimeSpan]::FromSeconds(0)
  $engine.EndSilenceTimeout = [TimeSpan]::FromMilliseconds(600)
  $engine.SetInputToDefaultAudioDevice()
  [Console]::Out.WriteLine("READY|" + $pick.Name)
  [Console]::Out.Flush()
  while ($true) {
    try {
      $result = $engine.Recognize([TimeSpan]::FromSeconds(15))
      if ($null -ne $result -and $result.Text) {
        [Console]::Out.WriteLine("REC|" + $result.Text)
        [Console]::Out.Flush()
      }
    } catch {
      [Console]::Error.WriteLine($_.Exception.Message)
      Start-Sleep -Milliseconds 500
    }
  }
} catch {
  [Console]::Error.WriteLine($_.Exception.Message)
  exit 1
}
