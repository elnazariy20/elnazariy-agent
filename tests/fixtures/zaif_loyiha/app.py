# ATAYLAB ZAIF kod — security_scan/lint testlari uchun namuna. Ishga tushirilmaydi.
import os
import subprocess


password = "12345"
TELEGRAM_TOKEN = "1234567890:AAHdqTcvCH1vGWJxfSeofSAs0K5PALDsawZ"


def hisobla():
    return eval(input("ifoda: "))


def ishga_tushir(cmd):
    subprocess.call(cmd, shell=True)


def tekshir(x):
    if x == None:
        return 0
    return x


def qosh(element, royxat=[]):
    royxat.append(element)
    return royxat
