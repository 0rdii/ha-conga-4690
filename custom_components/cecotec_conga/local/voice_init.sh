#!/bin/sh /etc/rc.common
START=99
STOP=10

start() {
    start-stop-daemon -S -b -m -p /tmp/conga_voice.pid -x /bin/sh -- /mnt/UDISK/bin/conga_voice_bridge.sh
}

stop() {
    rm -f /tmp/conga_voice.pid
    for p in $(ls /proc | grep '^[0-9]*$'); do
        c=$(tr '\0' ' ' < /proc/$p/cmdline 2>/dev/null)
        case "$c" in
            '/bin/sh /mnt/UDISK/bin/conga_voice_bridge.sh'*|'tail -n 0 -F /mnt/UDISK/log/app_logfile.temp'*) kill "$p" 2>/dev/null ;;
        esac
    done
    # Give the firmware its beep back.
    grep -q ' /usr/share/audio/english/sound_beep_beep.mp3 ' /proc/mounts && umount /usr/share/audio/english/sound_beep_beep.mp3
}
