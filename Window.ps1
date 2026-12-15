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
    if(!$ui.BookMode.IsChecked){return 'One MP4 per animation or video. Compatible MP4 files keep their original data.'}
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
    $ui.OneButton.IsEnabled=$false
    $ui.BookOptions.IsEnabled=$ui.Pdf.IsEnabled=$ui.Cbz.IsEnabled=[bool]$ui.BookMode.IsChecked
    $ui.VideoNote.Opacity=if($ui.VideoMode.IsChecked){1}else{0.55}
    $ui.ExtraSmooth.Visibility=if($ui.Pdf.IsChecked){'Visible'}else{'Collapsed'}
    $ui.ExportBox.IsEnabled=$ui.PickExport.IsEnabled=(!$ui.InPlace.IsChecked)
    $valid=$ui.SourceBox.Text.Trim() -and ($ui.InPlace.IsChecked -or $ui.ExportBox.Text.Trim())
    $modes=$ui.BookMode.IsChecked -or $ui.VideoMode.IsChecked
    $ui.PreviewButton.IsEnabled=($valid -and $modes)
    if(!$modes){
        Show-Notice 'Choose an output' 'Turn on Comic books, Animations & video, or both.'
        return
    }
    if($valid){
        if($ui.BookMode.IsChecked -and $ui.RenameOld.IsChecked){
            Show-Notice 'Preview before renaming' 'Matching old books will be listed with their new names. No files change during preview.'
        }else{
            Show-Notice 'Ready to preview' (Get-ZoomLabel)
        }
    }else{
        Show-Notice 'Choose a source folder to begin' 'Select an export folder or save beside originals. Preview files before exporting.'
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
    $ui.OneButton.IsEnabled=(!$state.worker -and [bool]$row.Record.token)
    $ui.OneButton.Content=if($row.Record.rename_from){'Rename selected'}else{'Export selected'}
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
    if($r.kind -eq 'video'){
        $ui.Details.Text=$r.detail
        $ui.Location.Text="Source: "+$r.source+[Environment]::NewLine+"Output: "+$r.output
        $ui.PageList.Text=switch($r.action){
            'copy' {'Compatible MP4. No re-encoding.'}
            'remux' {'Keep the H.264 video stream. Convert incompatible audio to AAC.'}
            'convert' {'H.264 MP4 with original timing. Audio tracks are kept when present.'}
            default {''}
        }
    }elseif($r.count){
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
function Update-Totals {
    $ready=@($state.rows | Where-Object {$_.Record.token})
    $video=@($ready | Where-Object {$_.Record.kind -eq 'video'}).Count
    $rename=@($ready | Where-Object {$_.Record.rename_from}).Count
    $books=$ready.Count-$video-$rename
    $saved=@($state.rows | Where-Object {$_.Done}).Count
    $kept=@($state.rows | Where-Object {$_.Record.existing}).Count
    $held=$state.rows.Count-$ready.Count-$saved-$kept
    $totals=@()
    if($books){$totals+="$books $(Get-BookFormat)"}
    if($video){$totals+="$video MP4"}
    if($rename){$totals+="$rename to rename"}
    if($saved){$totals+="$saved completed"}
    if($kept){$totals+="$kept existing"}
    if($held){$totals+="$held on hold"}
    $ui.Summary.Text=($totals -join '    ·    ')
    $ui.CreateButton.IsEnabled=($ready.Count -gt 0)
    $verb=if($rename -and $ready.Count -eq $rename){'Rename all'}elseif($rename){'Export & rename'}else{'Export all'}
    $ui.CreateButton.Content=if($ready.Count){"$verb ($($ready.Count))"}else{'Export all'}
    $ui.Status.Text=if($rename){
        "Export will rename $rename verified books. Existing targets stay untouched."
    }elseif($ready.Count){
        'Check a row for details. Export all includes only ready items.'
    }elseif($held){'Select an item on hold to review the reason.'}
    elseif($saved){'Export complete. Preview again to check for changes.'}
    else{'All outputs already exist. No changes needed.'}
}
function Show-Plan($records){
    $state.rows=@(foreach($r in $records){
        $video=$r.kind -eq 'video'
        if(!$video -and !$r.count -and !$r.issues.Count -and !$r.kept.Count -and !$r.notes.Count){continue}
        if(!$video -and !$r.count -and $r.kept.Count -and !$r.issues.Count){$r.existing=$true}
        $label=if($r.rename_from){'Rename'}elseif($r.token){'Ready'}elseif($r.existing){'Existing'}else{'On hold'}
        $message=@($r.issues)+@($r.notes)
        if($r.kept.Count){$message+=('Existing books kept: '+($r.kept -join ', '))}
        $name=if($r.output){[IO.Path]::GetFileName($r.output)}else{$r.name}
        $extra=if($video -and $r.existing){'MP4   ·   Kept'}elseif($video){switch($r.action){
            'copy' {'MP4   ·   No encoding'}
            'remux' {'MP4   ·   Keep video'}
            'convert' {'MP4   ·   Convert'}
            default {'Video'}
        }}elseif($r.count){"$(Get-BookFormat)   ·   $($r.count) pages"}else{'Folder'}
        $tint=if($r.existing){'#66738A'}elseif(!$r.token){'#A34D06'}elseif($video){'#067663'}else{'#5144BD'}
        [pscustomobject]@{Name=$name;Folder=$r.folder;Record=$r;Message=($message -join [Environment]::NewLine).Trim()
            Caption="$label   ·   $extra";Tint=$tint;Done=$false}
    })
    if(!$state.rows.Count){
        Show-Notice 'No matching files' 'Check your source folder and output options.'
        return
    }
    Show-Records
    Update-Totals
}
function Show-Saved($results){
    $index=$ui.Books.SelectedIndex
    $done=@{}
    foreach($entry in $results){$done[$entry.token]=$entry}
    foreach($row in $state.rows){
        if(!$row.Record.token -or !$done.ContainsKey($row.Record.token)){continue}
        $entry=$done[$row.Record.token]
        $row.Record.token=''
        if($entry.saved){
            $row.Done=$true
            $row.Tint='#067663'
            $row.Caption=if($entry.renamed){'Renamed'}elseif($entry.action -eq 'copy'){'Copied   ·   Original MP4'}elseif($entry.action){'Saved   ·   MP4'}else{"Saved   ·   $($row.Record.count) pages"}
        }else{
            $row.Tint='#A34D06'
            $row.Caption='Skipped   ·   Review details'
            $row.Message=$entry.issue
        }
    }
    Show-Records
    $ui.Books.SelectedIndex=$index
    Update-Totals
}
function Set-Working($busy){
    $ui.Settings.IsEnabled=!$busy
    $ui.PreviewButton.IsEnabled=!$busy
    if($busy){$ui.OneButton.IsEnabled=$false}
    $ui.Progress.Visibility=if($busy){'Visible'}else{'Collapsed'}
    $form.Cursor=if($busy){[Windows.Input.Cursors]::AppStarting}else{[Windows.Input.Cursors]::Arrow}
}
function Start-Reader([bool]$writing,[bool]$single=$false){
    if($state.worker){return}
    $to=if($ui.InPlace.IsChecked){$ui.SourceBox.Text}else{$ui.ExportBox.Text}
    $params=@{Source=$ui.SourceBox.Text.Trim().Trim('"');OutputDir=$to.Trim().Trim('"');Format=(Get-BookFormat);Json=$true}
    if($ui.BookMode.IsChecked -and $ui.RenameOld.IsChecked){$params.RenameOld=$true}
    if($ui.VideoMode.IsChecked){$params.Videos=$true}
    if(!$ui.BookMode.IsChecked){$params.VideoOnly=$true}
    if($ui.MixedSizes.IsChecked){$params.MixedSizes=$true}
    if($ui.BookMode.IsChecked -and $ui.Pdf.IsChecked -and $ui.ExtraSmooth.IsChecked){$params.ExtraSmooth=$true}
    if(!$params.Source -or !$params.OutputDir){return}
    if($writing){
        $params.BatchTokens=[string[]]@($state.rows | ForEach-Object {if($_.Record.token){$_.Record.token}})
        if($single){
            if(!$ui.Books.SelectedItem.Record.token){return}
            $params.BatchTokens=[string[]]@($ui.Books.SelectedItem.Record.token)
        }
        if(!$params.BatchTokens.Count){return}
        $params.Write=$true
        $ui.Status.Text="Exporting $($params.BatchTokens.Count) items. Please keep this window open."
    }else{
        Reset-Plan
        Show-Notice 'Checking folders and media…' 'Preview only. No files will be created.'
    }
    $ui.CreateButton.IsEnabled=$false
    Set-Working $true
    $state.writing=$writing
    $state.report=[hashtable]::Synchronized(@{Text=''})
    $params.ProgressState=$state.report
    $state.worker=[PowerShell]::Create()
    $null=$state.worker.AddCommand((Join-Path $PSScriptRoot 'Reader.ps1')).AddParameters($params)
    $state.pending=$state.worker.BeginInvoke()
    $timer.Start()
}
function Receive-Reader {
    if(!$state.worker){return}
    if(!$state.pending.IsCompleted){
        if($state.report.Text){
            $ui.Status.Text=$state.report.Text
            $ui.Status.ToolTip=$state.report.Text
        }
        return
    }
    $ui.Status.ToolTip=$null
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
        Show-Book
    }
}
foreach($field in @($ui.SourceBox,$ui.ExportBox)){
    $field.Add_PreviewDragOver({
        param($sender,$e)
        if($e.Data.GetDataPresent([Windows.DataFormats]::FileDrop)){
            $e.Effects=[Windows.DragDropEffects]::Copy
            $e.Handled=$true
        }
    })
    $field.Add_PreviewDrop({
        param($sender,$e)
        if(!$e.Data.GetDataPresent([Windows.DataFormats]::FileDrop)){return}
        $e.Handled=$true
        $paths=$e.Data.GetData([Windows.DataFormats]::FileDrop)
        if($paths.Count -eq 1 -and [IO.Directory]::Exists($paths[0])){
            $sender.Text=$paths[0]
            $sender.CaretIndex=$sender.Text.Length
        }else{
            $ui.Status.Text='Drop one folder at a time.'
        }
    })
}
$timer.Add_Tick({Receive-Reader})
$ui.PickSource.Add_Click({Select-Location $ui.SourceBox 'Choose the source folder'})
$ui.PickExport.Add_Click({Select-Location $ui.ExportBox 'Choose the export folder'})
foreach($control in @($ui.InPlace,$ui.MixedSizes,$ui.BookMode,$ui.VideoMode)){
    $control.Add_Checked({Reset-Plan})
    $control.Add_Unchecked({Reset-Plan})
}
$ui.OneButton.Add_Click({Start-Reader $true $true})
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
