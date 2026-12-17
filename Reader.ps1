param(
 [Parameter(Mandatory=$true)][string]$Source,
 [Parameter(Mandatory=$true)][string]$OutputDir,
 [ValidateSet('pdf','cbz','mp4')][string]$Format='pdf',
 [switch]$Write, [switch]$ExtraSmooth, [switch]$RenameOld,
 [switch]$Videos, [switch]$VideoOnly, [switch]$MixedSizes, [switch]$CombineUnclear,
 [string]$Group, [switch]$Json, [string[]]$BatchTokens, [hashtable]$ProgressState
)
$ErrorActionPreference='Stop'
$exe = Join-Path $PSScriptRoot 'runtime\python.exe'
if(!(Test-Path -LiteralPath $exe -PathType Leaf)){
    $python = Get-Command python.exe -CommandType Application -ErrorAction SilentlyContinue
    if(!$python){throw 'Extract the full Windows release, or install Python and the dependencies in requirements.txt.'}
    $exe = $python.Source
}
$options=@()
if($BatchTokens){
 if(!$Write -or !$Json -or $Group){throw "Batch export requires a preview and -Write."}
 $options=@("--batch")
} elseif($Write){
 if(!$Group){throw 'Provide a -Group ID from the preview.'}
 $options=@('--write',$Group)
} elseif($Group){throw 'Use -Group only with -Write.'}
if($Videos){$options+="--videos"}
if($null -ne $ProgressState){$options+="--progress"}
if($VideoOnly){$options+="--video-only"}
if($CombineUnclear){$options+="--combine-unclear"}
if($MixedSizes){$options+="--mixed-sizes"}
if($Json){$options+="--json"}
if($ExtraSmooth){$options+="--extra-smooth"}
if($RenameOld){$options+="--rename-old"}
$arguments=@('-B','-X','utf8',(Join-Path $PSScriptRoot 'reader.py'),$Source,$OutputDir,$Format.ToLowerInvariant())+$options
function Read-ReaderLine {
 process {
    if($null -ne $ProgressState -and $_.StartsWith('@')){
        $ProgressState.Latest=ConvertFrom-Json -InputObject $_.Substring(1)
    }else{$_}
 }
}
if($BatchTokens){
 (ConvertTo-Json -InputObject $BatchTokens -Compress) | & $exe @arguments | Read-ReaderLine
}else{
 & $exe @arguments | Read-ReaderLine
}
if($LASTEXITCODE){throw 'Unable to finish. Check the paths and Python dependencies.'}
