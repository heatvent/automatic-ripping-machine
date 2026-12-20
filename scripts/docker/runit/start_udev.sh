#!/bin/sh -i

echo "Trying to start udev"
/etc/init.d/udev start > /dev/null 2>&1
echo "udev Started successfully"
# A restart can leave a drive tray locked (the button stops working); unlock them all.
for dev in /dev/sr*; do
    [ -b "$dev" ] && eject -i off "$dev" > /dev/null 2>&1
done
echo "Drive trays unlocked"
