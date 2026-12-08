<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.0 Transitional//EN"
"http://www.w3.org/TR/xhtml1/DTD/xhtml1-transitional.dtd">
<html xmlns="http://www.w3.org/1999/xhtml" lang="en" xml:lang="en">

<script type="text/javascript" src="http://code.jquery.com/jquery-latest.min.js"></script>
<link href="css/chaining.css" rel="stylesheet" type="text/css">

<head>
<script type="text/javascript">
$(function() {
	//Makes the top left table cell green.
    $('tr td:first').css('background','#00b300','text-shadow','0 0');
	$('tr td:first').css('text-shadow','0 0');
	$('tr td:first').css('color','#000000');
});
</script>
</head>
<title>Parts Chaining</title>
<body bgcolor="#ffffff"onLoad="self.focus();document.ID.search.focus()">
<p><img src="Images/chain.jpg" width="300" height="60"></p>
<p>Enter a Part number to get the latest in the chain.</p>
<form action="" method="get" name="ID" id="ID">
  <p>Part Number 
    <input name="search" value="" />&nbsp;&nbsp;
    <input name="submit" type="submit" value="Lookup" />
 </p>
</form>
