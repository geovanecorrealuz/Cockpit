param([Parameter(Mandatory = $true)][string]$Root)

$Root = (Resolve-Path $Root).Path
$pyw = Join-Path $Root ".venv\Scripts\pythonw.exe"
$script = Join-Path $Root "engenheiro_setup.pyw"
$icon = Join-Path $Root "assets\icone.ico"
$desktop = [Environment]::GetFolderPath("Desktop")
$lnk = Join-Path $desktop "Engenheiro de Setup LMU.lnk"

$shell = New-Object -ComObject WScript.Shell
$s = $shell.CreateShortcut($lnk)
$s.TargetPath = $pyw
$s.Arguments = '"' + $script + '"'
$s.WorkingDirectory = $Root
$s.IconLocation = $icon + ",0"
$s.Description = "Engenheiro de Setup LMU"
$s.Save()
Write-Output "Atalho criado: $lnk"
