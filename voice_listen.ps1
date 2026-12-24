# Krishna microphone listener. Uses Windows built-in speech recognition (no install needed).
# Prints one line per recognized phrase:  REC|<text>
# Prints READY|<recognizer name> once the microphone is open.
$ErrorActionPreference = "Stop"

try {
  [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
} catch {}

try {
  Add-Type -AssemblyName System.Speech
  $installed = [System.Speech.Recognition.SpeechRecognitionEngine]::InstalledRecognizers()
  if ($null -eq $installed -or $installed.Count -eq 0) {
    [Console]::Error.WriteLine("No Windows speech recognizer is installed. Open Settings > Time and language > Speech and add English (your region).")
    exit 1
  }
  # Commands are English, so use an English recognizer first. Then the Windows language, then the first one.
  $ui = [System.Globalization.CultureInfo]::CurrentUICulture
  $pick = $installed | Where-Object { $_.Culture.Name -eq "en-US" } | Select-Object -First 1
  if (-not $pick) { $pick = $installed | Where-Object { $_.Culture.Name -eq "en-IN" } | Select-Object -First 1 }
  if (-not $pick) { $pick = $installed | Where-Object { $_.Culture.Name -like "en-*" } | Select-Object -First 1 }
  if (-not $pick) { $pick = $installed | Where-Object { $_.Culture.Name -eq $ui.Name } | Select-Object -First 1 }
  if (-not $pick) { $pick = $installed | Select-Object -First 1 }
  $names = ($installed | ForEach-Object { $_.Name + " (" + $_.Culture.Name + ")" }) -join ", "
  [Console]::Out.WriteLine("INFO|Recognizers: " + $names)

  $engine = New-Object System.Speech.Recognition.SpeechRecognitionEngine -ArgumentList $pick
  $engine.LoadGrammar((New-Object System.Speech.Recognition.DictationGrammar))
  $engine.InitialSilenceTimeout = [TimeSpan]::FromSeconds(5)
  $engine.BabbleTimeout = [TimeSpan]::FromSeconds(0)
  $engine.EndSilenceTimeout = [TimeSpan]::FromMilliseconds(600)
  try {
    $engine.SetInputToDefaultAudioDevice()
  } catch {
    [Console]::Error.WriteLine("Cannot open the microphone: " + $_.Exception.Message)
    [Console]::Error.WriteLine("Check that a microphone is connected. Also allow desktop apps: Settings > Privacy & security > Microphone > Let desktop apps access your microphone.")
    exit 2
  }
  [Console]::Out.WriteLine("READY|" + $pick.Name + " (" + $pick.Culture.Name + ")")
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
