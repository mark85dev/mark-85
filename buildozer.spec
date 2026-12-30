[app]
title = МАРК-85
package.name = mark85
package.domain = ru.mark85.assistant
source.dir = .
source.include_exts = py,json,txt,png
version = 1.0.0
requirements = python3,kivy==2.3.1,pyjnius,requests
p4a.branch = develop
p4a.commit = d2ee8c5
orientation = portrait
fullscreen = True
android.permissions = RECORD_AUDIO,INTERNET
android.api = 34
android.minapi = 24
android.archs = arm64-v8a,armeabi-v7a
android.allow_backup = True

[buildozer]
log_level = 2
warn_on_root = 1
