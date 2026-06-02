# zgx-status

Login status overview for the NVIDIA DGX Spark (GB10). Prints hardware temps, unified memory, and AI service states on every interactive login.

## Usage

```bash
# Run directly (no install needed)
python3 zgx-status.py

# Install system-wide (runs on every login for all users)
./install.sh

# Uninstall
sudo rm /usr/local/bin/zgx-status /etc/profile.d/zgx-status.sh
```
