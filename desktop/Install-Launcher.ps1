[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$LauncherFiles,
    [string]$InstallRoot=(Join-Path $env:LOCALAPPDATA 'DarkSc0r/Launcher'),
    [Parameter(Mandatory)][string]$StudioData,
    [Parameter(Mandatory)][string]$MediaTools,
    [Parameter(Mandatory)][string]$ApprovedFeed,
    [switch]$RegisterShortcuts,
    [switch]$InstallApprovedBuild
)
$ErrorActionPreference='Stop'
$source=(Resolve-Path -LiteralPath $LauncherFiles).Path
$root=[IO.Path]::GetFullPath($InstallRoot)
$bin=Join-Path $root 'Application'
if(Test-Path -LiteralPath $bin){ throw 'The launcher is already installed here. Use its Studio update controls, or choose a separate launcher folder.' }
if(!$root.StartsWith([Environment]::GetFolderPath('LocalApplicationData')+[IO.Path]::DirectorySeparatorChar,[StringComparison]::OrdinalIgnoreCase)){
    throw 'Install per-user under Local AppData.'
}
foreach($path in @($root,(Split-Path -Parent $root))){
    if((Test-Path -LiteralPath $path) -and ((Get-Item -LiteralPath $path).Attributes -band [IO.FileAttributes]::ReparsePoint)){
        throw 'Linked install folders are unsupported.'
    }
}
if (!(Test-Path -LiteralPath (Join-Path $source 'DarkSc0rLauncher.exe'))){throw 'Build the reviewed launcher executable first.'}
New-Item -ItemType Directory -Path $root -Force | Out-Null
Copy-Item -LiteralPath $source -Destination $bin -Recurse
$exe=Join-Path $bin 'DarkSc0rLauncher.exe'
$studioExe=Join-Path $bin 'DarkSc0rStudio.exe'
Copy-Item -LiteralPath $exe -Destination $studioExe
function Start-Checked([string[]]$Arguments) {
    $options=[Diagnostics.ProcessStartInfo]::new()
    $options.FileName=$exe
    $options.UseShellExecute=$false
    foreach($argument in $Arguments){$options.ArgumentList.Add($argument)}
    $process=[Diagnostics.Process]::Start($options)
    $process.WaitForExit()
    if($process.ExitCode -ne 0){throw "Launcher setup returned $($process.ExitCode)."}
}
Start-Checked @('--home',$root,'--configure','--data',[IO.Path]::GetFullPath($StudioData),'--tools',[IO.Path]::GetFullPath($MediaTools),'--feed',[IO.Path]::GetFullPath($ApprovedFeed))
if($InstallApprovedBuild){Start-Checked @('--home',$root,'--install-latest','--result',(Join-Path $root 'install-result.json'))}
if($RegisterShortcuts){
    $ws=New-Object -ComObject WScript.Shell
    $start=Join-Path ([Environment]::GetFolderPath('Programs')) 'Dark Sc0r'
    New-Item -ItemType Directory -Path $start -Force | Out-Null
    function Shortcut($Folder,$Name,$Target,$Mode){
        $destination=Join-Path $Folder ($Name+'.lnk')
        if(Test-Path -LiteralPath $destination){throw "A shortcut named $Name already exists."}
        $link=$ws.CreateShortcut($destination)
        $link.TargetPath=$Target
        $link.Arguments='--home "'+$root+'"'+$Mode
        $link.WorkingDirectory=$bin
        $link.IconLocation=$Target+',0'
        $link.Save()
    }
    Shortcut ([Environment]::GetFolderPath('DesktopDirectory')) 'Dark Sc0r Launcher' $exe ''
    Shortcut $start 'Dark Sc0r Launcher' $exe ''
    Shortcut $start 'Dark Sc0r Studio' $studioExe ' --studio'
}
Write-Output $exe
