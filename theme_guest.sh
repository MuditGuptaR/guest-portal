#!/bin/sh
# Custom openNDS 10.3+ ThemeSpec handler
# Fetches HTML & live PIN from Oracle VPS (Coolify) and authenticates natively via openNDS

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
  if wget -4 -q -T 3 -O "${CACHE_HTML}.tmp" "${VPS_BASE_URL}/portal" 2>/dev/null && [ -s "${CACHE_HTML}.tmp" ]; then
    mv "${CACHE_HTML}.tmp" "$CACHE_HTML"
  else
    rm -f "${CACHE_HTML}.tmp"
  fi
}

html_escape() {
  printf '%s' "$1" | sed 's/&/\&amp;/g; s/</\&lt;/g; s/>/\&gt;/g; s/"/\&quot;/g; s/|//g'
}

render_page() {
  state="$1"
  err_msg="$2"
  safe_user=$(html_escape "$username")
  safe_email=$(html_escape "$emailaddress")
  fetch_template
  if [ -f "$CACHE_HTML" ]; then
    sed \
      -e "s|{{STATE}}|$state|g" \
      -e "s|{{ERROR}}|$err_msg|g" \
      -e "s|{{FAS}}|$fas|g" \
      -e "s|{{USERNAME}}|$safe_user|g" \
      -e "s|{{EMAIL}}|$safe_email|g" \
      "$CACHE_HTML"
  elif [ "$state" = "success" ]; then
    echo "<!DOCTYPE html><html><body style='font-family:sans-serif;text-align:center;padding:40px'><h2>You're Connected!</h2><p>Your device now has internet access.</p></body></html>"
  else
    echo "<!DOCTYPE html><html><body style='font-family:sans-serif;text-align:center;padding:40px'><h2>Guest Wi-Fi</h2><form action='/opennds_preauth/' method='get'><input type='hidden' name='fas' value='$fas'><input name='username' placeholder='Name' required><br><br><input name='emailaddress' type='email' placeholder='Email' required><br><br><input name='guestpin' type='password' placeholder='PIN' required><br><br><button type='submit'>Connect</button></form></body></html>"
  fi
  exit 0
}

authorize_native() {
  configure_log_location
  . $mountpoint/ndscids/ndsinfo
  userinfo="$userinfo, user=$username, email=$emailaddress"
  auth_log
}

generate_splash_sequence() {
  # Fetch live PIN from Oracle VPS (3s timeout); fail-open if unconfigured or unreachable
  if [ -n "$VPS_BASE_URL" ] && [ -n "$API_SECRET" ]; then
    LIVE_PIN=$(wget -4 -q -T 3 -O- "${VPS_BASE_URL}/api/pin?secret=${API_SECRET}" 2>/dev/null)
  else
    LIVE_PIN=""
  fi

  # Fail-open if Oracle VPS is unreachable
  if [ -z "$LIVE_PIN" ]; then
    username="${username:-guest}"
    emailaddress="${emailaddress:-vps-offline}"
    authorize_native
    render_page "success" ""
  fi

  # Rate limit: 5 wrong PINs = 5 min (300s) cooldown in /tmp/ RAM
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
    render_page "login" "Too many wrong PIN attempts. Try again in ${LEFT} min."
  fi

  # Form submitted?
  if [ -n "$guestpin" ] || [ -n "$username" ] || [ -n "$emailaddress" ]; then
    if [ -z "$username" ] || [ -z "$emailaddress" ]; then
      render_page "login" "Please enter your name and email."
    fi

    if [ "$guestpin" != "$LIVE_PIN" ]; then
      TRIES=$(( ${TRIES:-0} + 1 ))
      echo "$TRIES $NOW" > "$RL_FILE"
      if [ "$TRIES" -ge 5 ]; then
        render_page "login" "Too many wrong PIN attempts. Try again in 5 min."
      fi
      render_page "login" "Incorrect Guest PIN. Please try again."
    fi

    rm -f "$RL_FILE"
    authorize_native
    if [ "$ndsstatus" = "authenticated" ]; then
      render_page "success" ""
    else
      render_page "login" "Session expired. Please try again."
    fi
  fi

  render_page "login" ""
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

additionalthemevars="username emailaddress guestpin"
fasvarlist="$fasvarlist $additionalthemevars"
