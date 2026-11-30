#!/bin/sh
# Custom openNDS 10.3+ ThemeSpec handler
# Verifies Guest PIN or Member Username/Password against Oracle VPS (/api/verify)

title="theme_guest"

PORTAL_ENV="/etc/opennds/portal.env"
[ -f "$PORTAL_ENV" ] && . "$PORTAL_ENV"
CACHE_HTML="/tmp/nds_portal.html"

header() {
  :
}

footer() {
  exit 0
}

fetch_template() {
  [ -z "$VPS_BASE_URL" ] && return
  if wget -4 -q -T 3 -O "${CACHE_HTML}.tmp" "${VPS_BASE_URL}/portal" 2>/dev/null && [ -s "${CACHE_HTML}.tmp" ]; then
    mv "${CACHE_HTML}.tmp" "$CACHE_HTML"
  else
    rm -f "${CACHE_HTML}.tmp"
  fi
}

html_escape() {
  printf '%s' "$1" | sed 's/&/\&amp;/g; s/</\&lt;/g; s/>/\&gt;/g; s/"/\&quot;/g; s/|//g'
}

urlencode() {
  printf '%s' "$1" | sed 's/%/%25/g; s/&/%26/g; s/=/%3D/g; s/+/%2B/g; s/ /%20/g'
}

render_page() {
  state="$1"
  err_msg="$2"
  mode="${3:-pin}"
  safe_user=$(html_escape "$username")
  safe_email=$(html_escape "$emailaddress")
  fetch_template
  if [ -f "$CACHE_HTML" ]; then
    sed \
      -e "s|{{STATE}}|$state|g" \
      -e "s|{{MODE}}|$mode|g" \
      -e "s|{{ERROR}}|$err_msg|g" \
      -e "s|{{FAS}}|$fas|g" \
      -e "s|{{USERNAME}}|$safe_user|g" \
      -e "s|{{EMAIL}}|$safe_email|g" \
      "$CACHE_HTML"
  elif [ "$state" = "success" ]; then
    echo "<!DOCTYPE html><html><body style='font-family:sans-serif;text-align:center;padding:40px'><h2>You're Connected!</h2><p>Your device now has internet access.</p></body></html>"
  else
    echo "<!DOCTYPE html><html><body style='font-family:sans-serif;text-align:center;padding:40px'><h2>Guest Wi-Fi</h2><form action='/opennds_preauth/' method='get'><input type='hidden' name='fas' value='$fas'><input type='hidden' name='authmode' value='pin'><input name='username' placeholder='Name' required><br><br><input name='emailaddress' type='email' placeholder='Email' required><br><br><input name='guestpin' type='password' placeholder='PIN' required><br><br><button type='submit'>Connect</button></form></body></html>"
  fi
  exit 0
}

authorize_native() {
  configure_log_location
  . $mountpoint/ndscids/ndsinfo
  userinfo="$userinfo, mode=${authmode:-pin}, user=$username, email=$emailaddress"
  auth_log
}

generate_splash_sequence() {
  CUR_MODE="${authmode:-pin}"

  # Rate limit: 5 wrong attempts = 5 min (300s) cooldown in /tmp/ RAM
  RL_ID=$(printf '%s' "${clientmac:-$clientip}" | tr -cd '0-9A-Fa-f.')
  RL_FILE="/tmp/nds_rl_${RL_ID:-unknown}"
  NOW=$(date +%s)
  TRIES=0
  LAST_TS=0
  if [ -f "$RL_FILE" ]; then
    read TRIES LAST_TS < "$RL_FILE" 2>/dev/null
    [ $((NOW - LAST_TS)) -ge 300 ] && TRIES=0
  fi

  if [ "${TRIES:-0}" -ge 5 ]; then
    LEFT=$(( (300 - (NOW - LAST_TS) + 59) / 60 ))
    render_page "login" "Too many failed attempts. Try again in ${LEFT} min." "$CUR_MODE"
  fi

  # Form submitted?
  if [ -n "$guestpin" ] || [ -n "$memberpass" ] || [ -n "$username" ] || [ -n "$emailaddress" ]; then
    # Fail-open if VPS env not configured
    if [ -z "$VPS_BASE_URL" ] || [ -z "$API_SECRET" ]; then
      authorize_native
      render_page "success" "" "$CUR_MODE"
    fi

    POST_DATA="mode=$(urlencode "$CUR_MODE")&username=$(urlencode "$username")&emailaddress=$(urlencode "$emailaddress")&guestpin=$(urlencode "$guestpin")&password=$(urlencode "$memberpass")&ip=$(urlencode "$clientip")&mac=$(urlencode "$clientmac")"
    RESP=$(wget -4 -q -T 4 --post-data="$POST_DATA" -O- "${VPS_BASE_URL}/api/verify?secret=${API_SECRET}" 2>/dev/null)

    # Fail-open if Oracle VPS is unreachable
    if [ -z "$RESP" ]; then
      username="${username:-guest}"
      emailaddress="${emailaddress:-vps-offline}"
      authorize_native
      render_page "success" "" "$CUR_MODE"
    fi

    if [ "$RESP" = "OK" ]; then
      rm -f "$RL_FILE"
      authorize_native
      if [ "$ndsstatus" = "authenticated" ]; then
        render_page "success" "" "$CUR_MODE"
      else
        render_page "login" "Session expired. Please try again." "$CUR_MODE"
      fi
    fi

    TRIES=$(( ${TRIES:-0} + 1 ))
    echo "$TRIES $NOW" > "$RL_FILE"
    ERR_TEXT="${RESP#ERR:}"
    REMAINING=$(( 5 - TRIES ))
    if [ "$REMAINING" -le 0 ]; then
      ERR_TEXT="Too many failed attempts. Try again in 5 min."
    elif [ "$REMAINING" -eq 1 ]; then
      ERR_TEXT="${ERR_TEXT} (1 attempt left)"
    else
      ERR_TEXT="${ERR_TEXT} (${REMAINING} attempts left)"
    fi
    render_page "login" "$ERR_TEXT" "$CUR_MODE"
  fi

  render_page "login" "" "$CUR_MODE"
}

landing_page() {
  generate_splash_sequence
}

session_length="1440"
upload_rate="0"
download_rate="0"
upload_quota="0"
download_quota="0"
quotas="$session_length $upload_rate $download_rate $upload_quota $download_quota"

ndscustomparams=""
ndscustomimages=""
ndscustomfiles=""
ndsparamlist="$ndsparamlist $ndscustomparams $ndscustomimages $ndscustomfiles"

additionalthemevars="authmode username emailaddress guestpin memberpass"
fasvarlist="$fasvarlist $additionalthemevars"
