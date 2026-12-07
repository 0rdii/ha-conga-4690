#!/bin/sh
# cecotec_conga voice bridge (installed by Home Assistant).
#
# The 4690 firmware only ships English and Mandarin voices; with the robot set
# to another language it logs "handlePlaySoundMsg audio N" and plays nothing.
# This script plays the matching recording in the voice chosen in Home
# Assistant (written to MODE_FILE): custom, english, mandarin, beep or off.
LOG=/mnt/UDISK/log/app_logfile.temp
CFG=/mnt/UDISK/config/device_config.ini
MODE_FILE=/mnt/UDISK/config/conga_voice_mode
PLAYER=/bin/tinyplayer
CUSTOM_DIR=/mnt/UDISK/audio/custom
OWN_LOG=/mnt/UDISK/log/conga_voice_bridge.log
STATE=/tmp/conga_voice_bridge.last
# With no voice for the robot's language the firmware plays a beep instead, and
# that beep cuts our recording. It is muted with a bind mount of an empty file
# (nothing on flash changes; stopping the service or a reboot undoes it). The
# beep mode plays the original from the read-only firmware image.
FW_BEEP=/usr/share/audio/english/sound_beep_beep.mp3
ORIG_BEEP=/rom/usr/share/audio/english/sound_beep_beep.mp3
SILENCE=/tmp/conga_silence.mp3
# The robot clock runs on China time; quiet hours are set in local (Spanish) time.
LOCAL_TZ="CET-1CEST,M3.5.0,M10.5.0/3"

note() {
    size="$(wc -c < "$OWN_LOG" 2>/dev/null)"
    [ -n "$size" ] && [ "$size" -ge 100000 ] && mv -f "$OWN_LOG" "$OWN_LOG.1"
    echo "$(TZ=$LOCAL_TZ date '+%Y-%m-%d %H:%M:%S') $*" >> "$OWN_LOG"
}

map_audio() {
    case "$1" in
        1) echo sound_auto_clean_start.mp3 ;;
        2) echo sound_auto_clean_pause.mp3 ;;
        3) echo sound_auto_clean_stop.mp3 ;;
        4) echo sound_auto_clean_finish.mp3 ;;
        53) echo sound_start_go_charge.mp3 ;;
        108) echo sound_erro_wheel_up.mp3 ;;
        115) echo sound_erro_go_dock.mp3 ;;
        200) echo sound_localization_robot.mp3 ;;
        *) echo "" ;;
    esac
}

quiet_now() {
    open=$(sed -n 's/^quiet_hours_open=//p' "$CFG" 2>/dev/null)
    [ "$open" = "1" ] || return 1
    b=$(sed -n 's/^quiet_hours_begin_time=//p' "$CFG"); e=$(sed -n 's/^quiet_hours_end_time=//p' "$CFG")
    [ -n "$b" ] && [ -n "$e" ] || return 1
    h=$(TZ=$LOCAL_TZ date +%H); m=$(TZ=$LOCAL_TZ date +%M)
    now=$(( ${h#0} * 60 + ${m#0} ))
    if [ "$b" -le "$e" ]; then
        [ "$now" -ge "$b" ] && [ "$now" -lt "$e" ]
    else
        [ "$now" -ge "$b" ] || [ "$now" -lt "$e" ]
    fi
}

mute_firmware_beep() {
    grep -q " $FW_BEEP " /proc/mounts && return 0
    : > "$SILENCE"
    mount --bind "$SILENCE" "$FW_BEEP" 2>/dev/null || note "could not mute the firmware beep"
}

mute_firmware_beep
note "started"
tail -n 0 -F "$LOG" 2>/dev/null | while read -r line; do
    case "$line" in
        *"handlePlaySoundMsg audio "*)
            audio=$(echo "$line" | sed -n 's/.*handlePlaySoundMsg audio \([0-9][0-9]*\)!.*/\1/p')
            [ -n "$audio" ] || continue
            now=$(date +%s)
            last=""; [ -f "$STATE" ] && last=$(cat "$STATE")
            if [ "$audio" = "${last%%:*}" ] && [ $((now - ${last##*:})) -lt 3 ]; then continue; fi
            echo "$audio:$now" > "$STATE"
            mode=$(cat "$MODE_FILE" 2>/dev/null); [ -n "$mode" ] || mode=custom
            case "$mode" in
                off) note "audio $audio: silent"; continue ;;
                beep) path=$ORIG_BEEP; [ -f "$path" ] || path=$FW_BEEP ;;
                english) dir=/usr/share/audio/english ;;
                mandarin) dir=/usr/share/audio/mandarin ;;
                *) dir=$CUSTOM_DIR ;;
            esac
            if [ "$mode" != beep ]; then
                file=$(map_audio "$audio")
                path="$dir/$file"
                if [ -z "$file" ] || [ ! -f "$path" ]; then note "audio $audio ($mode): no recording"; continue; fi
            fi
            if quiet_now; then note "audio $audio: quiet hours"; continue; fi
            note "audio $audio ($mode): ${path##*/}"
            $PLAYER "$path" >/dev/null 2>&1 &
            ;;
    esac
done
