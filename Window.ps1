$ErrorActionPreference='Stop'
Add-Type -AssemblyName PresentationFramework
Add-Type -AssemblyName System.Windows.Forms
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
[xml]$markup=Get-Content -LiteralPath "$PSScriptRoot\MangaPress.xaml" -Raw -Encoding UTF8
$form=[Windows.Markup.XamlReader]::Load([Xml.XmlNodeReader]::new($markup))
$form.MaxHeight=[Windows.SystemParameters]::WorkArea.Height
$ui=@{}
foreach($item in $markup.SelectNodes('//*[@*[local-name()="Name"]]')){
    $id=$item.GetAttribute('Name','http://schemas.microsoft.com/winfx/2006/xaml')
    $ui[$id]=$form.FindName($id)
}
$state=@{rows=@(); worker=$null; writing=$false; pending=$null}
$timer=[Windows.Threading.DispatcherTimer]::new()
$timer.Interval=[TimeSpan]::FromMilliseconds(150)

function Get-BookFormat {
    if($ui.Cbz.IsChecked){return 'CBZ'}
    return 'PDF'
}
function Get-ZoomLabel {
    if($ui.Cbz.IsChecked){return 'CBZ keeps the original image files.'}
    if($ui.ExtraSmooth.IsChecked){return 'Extra smooth: 2× width and height. Larger PDFs, more memory.'}
    return 'Smooth zoom is on. PDF images keep their original resolution.'
}
function Show-Notice($title,$text){
    $ui.Results.Visibility='Collapsed'
    $ui.EmptyPanel.Visibility='Visible'
    $ui.EmptyTitle.Text=$title
    $ui.Hint.Text=$text
}
function Reset-Plan {
    $state.rows=@()
    $ui.Books.ItemsSource=$null
    $ui.Summary.Text='Read only'
    $ui.Status.Text='Originals stay in place. Existing files are never overwritten.'
    $ui.CreateButton.Content='Export all'
    $ui.CreateButton.IsEnabled=$false
    $ui.ExtraSmooth.Visibility=if($ui.Pdf.IsChecked){'Visible'}else{'Collapsed'}
    $ui.ExportBox.IsEnabled=$ui.PickExport.IsEnabled=(!$ui.InPlace.IsChecked)
    $valid=$ui.SourceBox.Text.Trim() -and ($ui.InPlace.IsChecked -or $ui.ExportBox.Text.Trim())
    $ui.PreviewButton.IsEnabled=[bool]$valid
    if($valid){
        if($ui.RenameOld.IsChecked){
            Show-Notice 'Preview before renaming' 'Matching old books will be listed with their new names. No files change during preview.'
        }else{
            Show-Notice 'Ready to preview' (Get-ZoomLabel)
        }
    }else{
        Show-Notice 'Choose your folders' (Get-ZoomLabel)
    }
}
function Select-Location($target,$description){
    $dialog=[Windows.Forms.FolderBrowserDialog]::new()
    $dialog.Description=$description
    $dialog.ShowNewFolderButton=$false
    if($dialog.ShowDialog() -eq 'OK'){$target.Text=$dialog.SelectedPath}
    $dialog.Dispose()
}
function Show-Book {
    $row=$ui.Books.SelectedItem
    if(!$row){return}
    $r=$row.Record
    $ui.FileName.Text=if($r.output){[IO.Path]::GetFileName($r.output)}else{$r.name}
    $ui.Location.Text="Source: "+$r.folder
    if($r.rename_from){
        $ui.Location.Text+=[Environment]::NewLine+"Rename: "+[IO.Path]::GetFileName($r.rename_from)+"  →  "+[IO.Path]::GetFileName($r.output)
        $ui.Location.Text+=[Environment]::NewLine+"Folder: "+[IO.Path]::GetDirectoryName($r.output)
    }elseif($r.output){$ui.Location.Text+=[Environment]::NewLine+"Output: "+$r.output}
    $ui.Warning.Text=$row.Message
    $ui.Warning.Visibility=if($row.Message){"Visible"}else{"Collapsed"}
    $ui.Details.Text=''
    $ui.PageList.Text=''
    if($r.count){
        $ui.Details.Text="First: "+$r.pages[0]+"     Last: "+$r.pages[-1]+[Environment]::NewLine+"Source pixels: "+($r.sizes -join ', ')
        $n=0
        $ui.PageList.Text=($r.pages | ForEach-Object {$n++; "$n.    $_"}) -join [Environment]::NewLine
    }
    $ui.DetailScroll.ScrollToTop()
}
function Show-Records {
    $ui.Books.ItemsSource=$null
    $ui.EmptyPanel.Visibility='Collapsed'
    $ui.Results.Visibility='Visible'
    $ui.Books.ItemsSource=$state.rows
    $ui.Books.SelectedIndex=0
}
function Show-Plan($records){
    $state.rows=@(foreach($r in $records){
        if(!$r.count -and !$r.issues.Count -and !$r.kept.Count){continue}
        $label=if($r.rename_from){'Rename'}elseif($r.token){'Ready'}elseif($r.existing){'Existing'}else{'On hold'}
        $message=$r.issues -join [Environment]::NewLine
        if($r.kept.Count){
            $message+=([Environment]::NewLine+'Existing files kept: '+($r.kept -join ', ')).TrimEnd()
        }
        $name=if($r.output){[IO.Path]::GetFileName($r.output)}else{$r.name}
        [pscustomobject]@{Name=$name;Folder=$r.folder;Record=$r;Message=$message.Trim()
            Caption="$label   ·   $($r.count) images"}
    })
    $count=$state.rows.Count
    $ready=@($state.rows | Where-Object {$_.Record.token}).Count
    $existing=@($state.rows | Where-Object {$_.Record.existing}).Count
    $rename=@($state.rows | Where-Object {$_.Record.rename_from}).Count
    $ui.Summary.Text="$($ready-$rename) new   ·   $rename to rename   ·   $existing existing   ·   $($count-$ready-$existing) on hold"
    if(!$count){
        Show-Notice 'No images found' 'Choose a folder with JPG, PNG or WebP images.'
        return
    }
    Show-Records
    $ui.CreateButton.IsEnabled=($ready -gt 0)
    $ui.CreateButton.Content=if($rename -and $ready -eq $rename){"Rename all ($ready)"}elseif($rename){"Export & rename ($ready)"}else{"Export all ($ready)"}
    $ui.Status.Text=if($rename){
        "$rename matching books will change names only. No file will be overwritten."
    }elseif($ready){
        Get-ZoomLabel
    }elseif($existing -eq $count){'All output files already exist. No files will be changed.'}
    else{'No titles are ready. Select a folder to see why.'}
}
function Show-Saved($results){
    $done=@{}
    foreach($entry in $results){$done[$entry.token]=$entry}
    $total=0
    $renamed=0
    foreach($row in $state.rows){
        if(!$row.Record.token){continue}
        $entry=$done[$row.Record.token]
        if($entry.saved){
            if($entry.renamed){
                $row.Caption="Renamed   ·   $($row.Record.count) pages"
                $renamed++
            }else{
                $row.Caption="Saved   ·   $($row.Record.count) pages"
            }
            $total++
        }else{
            $row.Caption='Skipped'
            $row.Message=$entry.issue
        }
    }
    Show-Records
    $ui.Summary.Text="$($total-$renamed) saved   ·   $renamed renamed   ·   $($state.rows.Count-$total) skipped"
    $ui.Status.Text='Export finished. Preview again to check for changes.'
    $ui.CreateButton.Content='Export all'
    $ui.CreateButton.IsEnabled=$false
}
function Set-Working($busy){
    $ui.Settings.IsEnabled=!$busy
    $ui.Progress.Visibility=if($busy){'Visible'}else{'Collapsed'}
    $form.Cursor=if($busy){[Windows.Input.Cursors]::AppStarting}else{[Windows.Input.Cursors]::Arrow}
}
function Start-Reader([bool]$writing){
    if($state.worker){return}
    $to=if($ui.InPlace.IsChecked){$ui.SourceBox.Text}else{$ui.ExportBox.Text}
    $params=@{Source=$ui.SourceBox.Text.Trim().Trim('"');OutputDir=$to.Trim().Trim('"');Format=(Get-BookFormat);Json=$true}
    if($ui.RenameOld.IsChecked){$params.RenameOld=$true}
    if($ui.Pdf.IsChecked -and $ui.ExtraSmooth.IsChecked){$params.ExtraSmooth=$true}
    if(!$params.Source -or !$params.OutputDir){return}
    if($writing){
        $params.BatchTokens=[string[]]@($state.rows | ForEach-Object {if($_.Record.token){$_.Record.token}})
        if(!$params.BatchTokens.Count){return}
        $params.Write=$true
        $ui.Status.Text="Exporting $($params.BatchTokens.Count) titles. Please keep this window open."
    }else{
        Reset-Plan
        Show-Notice 'Checking images…' 'Preview only. No files will be created.'
    }
    $ui.CreateButton.IsEnabled=$false
    Set-Working $true
    $state.writing=$writing
    $state.worker=[PowerShell]::Create()
    $null=$state.worker.AddCommand((Join-Path $PSScriptRoot 'Reader.ps1')).AddParameters($params)
    $state.pending=$state.worker.BeginInvoke()
    $timer.Start()
}
function Receive-Reader {
    if(!$state.worker -or !$state.pending.IsCompleted){return}
    $timer.Stop()
    try{
        $raw=$state.worker.EndInvoke($state.pending)
        if(!$raw.Count){throw ($state.worker.Streams.Error -join ' ')}
        $data=ConvertFrom-Json -InputObject ($raw -join '')
        if($data.error){throw $data.error}
        if($state.writing){Show-Saved $data.results}else{Show-Plan $data.folders}
    }catch{
        Reset-Plan
        Show-Notice 'Unable to finish' $_.Exception.Message
        $ui.Status.Text='Check your folders and preview again.'
    }finally{
        $state.worker.Dispose()
        $state.worker=$null
        Set-Working $false
    }
}
$timer.Add_Tick({Receive-Reader})
$ui.PickSource.Add_Click({Select-Location $ui.SourceBox 'Choose the source folder'})
$ui.PickExport.Add_Click({Select-Location $ui.ExportBox 'Choose the export folder'})
$ui.InPlace.Add_Click({Reset-Plan})
$ui.RenameOld.Add_Checked({Reset-Plan})
$ui.RenameOld.Add_Unchecked({Reset-Plan})
$ui.SourceBox.Add_TextChanged({Reset-Plan})
$ui.ExportBox.Add_TextChanged({Reset-Plan})
$ui.Cbz.Add_Checked({Reset-Plan})
$ui.Pdf.Add_Checked({Reset-Plan})
$ui.ExtraSmooth.Add_Checked({Reset-Plan})
$ui.ExtraSmooth.Add_Unchecked({Reset-Plan})
$ui.Books.Add_SelectionChanged({Show-Book})
$ui.PreviewButton.Add_Click({Start-Reader $false})
$ui.CreateButton.Add_Click({Start-Reader $true})
$form.Add_Closing({
    if($state.worker -and $state.writing){
        $_.Cancel=$true
        $ui.Status.Text='Please wait for the export to finish before closing.'
    }
})
Reset-Plan
if(!$env:READER_UI_TEST){$null=$form.ShowDialog()}
