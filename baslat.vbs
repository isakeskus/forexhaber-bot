' Forex haber botunu penceresiz baslatir. Kayitlar: bot.log
Set sh = CreateObject("WScript.Shell")
sh.CurrentDirectory = "C:\Users\isake\Forexhaber"
sh.Run """C:\Python313\pythonw.exe"" ""C:\Users\isake\Forexhaber\bot.py""", 0, False
