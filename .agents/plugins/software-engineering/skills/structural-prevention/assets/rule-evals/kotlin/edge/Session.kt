package edge

import core.Admission
import core.Window
import core.admit

/** Only this directory can read the clock. */
fun admitNow(window: Window): Admission = admit(window, System.currentTimeMillis())
