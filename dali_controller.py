"""
dali_controller.py — Full smooth bidirectional dimming for Xitanium

CONFIRMED PROTOCOL:
  Register 0x0200:
    bit 0 (0x0001) — toggle ON/OFF (short press)
    bit 1 (0x0002) — OFF (long press)
    bit 3 (0x0008) — DIM DOWN (continuous fade while held)

  Register 0x0201:
    bit 0 (0x0001) — BRIGHTEN UP (continuous fade while held)

Smooth bidirectional dimming:
  Dim down: hold 0x0200 = 0x0008 for proportional time
  Brighten: hold 0x0201 = 0x0001 for proportional time
  Calculated based on percentage change × full-cycle duration
"""

import os
import asyncio
import logging
from pymodbus.client import AsyncModbusTcpClient

log = logging.getLogger("dali")

PLC_IP = os.environ.get("PLC_HOST", "127.0.0.1")
PLC_PORT = 502
REG_MAIN     = 0x0200
REG_BRIGHTEN = 0x0201

# Bit values
BIT_TOGGLE   = 0x0001   # in REG_MAIN
BIT_OFF      = 0x0002   # in REG_MAIN
BIT_DIM      = 0x0008   # in REG_MAIN
BIT_BRIGHTEN = 0x0001   # in REG_BRIGHTEN

# Timing — calibrated for this Xitanium driver
SHORT_PULSE_SEC      = 0.15     # short press duration 0.15
DIM_FULL_TIME_SEC    = 5.0       # time to dim from 100% to minimum 5
BRIGHTEN_FULL_TIME   = 15.0      # time to brighten from minimum to 100%


class DALIController:
    def __init__(self, ip: str = PLC_IP, port: int = PLC_PORT):
        self.ip = ip
        self.port = port
        self.client: AsyncModbusTcpClient | None = None
        self.connected = False
        self.simulated = False         # True when running without PLC
        self.is_on = False
        self.brightness = 0           # estimated current %

    async def connect(self) -> bool:
        if os.environ.get("DALI_SIMULATION", "true").lower() != "false":
            self.simulated = self.connected = True
            return True
        try:
            self.client = AsyncModbusTcpClient(host=self.ip, port=self.port)
            await self.client.connect()
            self.connected = self.client.connected
            if self.connected:
                log.info(f"Connected to PLC at {self.ip}")
                # Clear both registers
                await self._write_main(0)
                await self._write_brighten(0)
                # Assume light is in unknown state — leave as is
                # Will sync state when first command is sent
                self.is_on = False
                self.brightness = 0
            return self.connected
        except Exception as e:
            log.error(f"Connect failed: {e}")
            # ── Simulation fallback ──────────────────────────────────
            log.warning("★ PLC unreachable — switching to SIMULATION mode")
            self.simulated = True
            self.connected = True      # pretend connected so control loop works
            self.is_on = False
            self.brightness = 0
            return True

    async def disconnect(self):
        if self.simulated:
            log.info("[SIM] Disconnected (simulation)")
            self.connected = False
            return
        if self.client:
            try:
                await self._write_main(0)
                await self._write_brighten(0)
                self.client.close()
            except: pass
        self.connected = False

    async def _write_main(self, value: int) -> bool:
        if self.simulated:
            log.debug(f"[SIM] write REG_MAIN = 0x{value:04X}")
            return True
        if not self.client or not self.connected: return False
        try:
            r = await self.client.write_register(address=REG_MAIN, value=value)
            return not r.isError()
        except Exception as e:
            log.error(f"Write error: {e}")
            self.connected = False
            return False

    async def _write_brighten(self, value: int) -> bool:
        if self.simulated:
            log.debug(f"[SIM] write REG_BRIGHTEN = 0x{value:04X}")
            return True
        if not self.client or not self.connected: return False
        try:
            r = await self.client.write_register(address=REG_BRIGHTEN, value=value)
            return not r.isError()
        except Exception as e:
            log.error(f"Write error: {e}")
            self.connected = False
            return False

    # ── Primitives ──────────────────────────────────────────────────────────
    async def _short_press(self):
        """Pulse toggle bit briefly."""
        await self._write_main(BIT_TOGGLE)
        await asyncio.sleep(SHORT_PULSE_SEC)
        await self._write_main(0)

    async def _hold_dim(self, duration: float):
        """Hold dim bit for given seconds — smooth fade down."""
        await self._write_main(BIT_DIM)
        await asyncio.sleep(duration)
        await self._write_main(0)

    async def _hold_brighten(self, duration: float):
        """Hold brighten bit for given seconds — smooth fade up."""
        await self._write_brighten(BIT_BRIGHTEN)
        await asyncio.sleep(duration)
        await self._write_brighten(0)

    # ── High-level commands ──────────────────────────────────────────────────
    async def turn_on(self):
        """Ensure light is ON at 100%."""
        if not self.is_on:
            log.info("→ Turn ON")
            await self._short_press()
            await asyncio.sleep(0.4)
            self.is_on = True
        self.brightness = 100

    async def turn_off(self):
        """Long press OFF — guaranteed off (no fade)."""
        log.info("→ OFF (instant)")
        await self._write_main(BIT_OFF)
        await asyncio.sleep(0.5)
        await self._write_main(0)
        await asyncio.sleep(0.3)
        self.is_on = False
        self.brightness = 0

    async def smooth_off(self):
        """Fade down smoothly to minimum then turn OFF."""
        log.info("→ Smooth fade off")
        if not self.is_on:
            return
        # Dim down from current brightness to minimum
        current = self.brightness
        if current > 0:
            duration = (current / 100.0) * DIM_FULL_TIME_SEC
            log.info(f"  Dim from {current}% to 0 over {duration:.2f}s")
            await self._hold_dim(duration)
            await asyncio.sleep(0.2)
        # Now send long press OFF to fully turn off
        await self._write_main(BIT_OFF)
        await asyncio.sleep(0.5)
        await self._write_main(0)
        await asyncio.sleep(0.3)
        self.is_on = False
        self.brightness = 0

    async def go_to_brightness(self, target_pct: int):
        """
        SMOOTH transition from current brightness to target.
        Uses dim-down or brighten-up bits depending on direction.
        All transitions are smooth — including ON, OFF, and dim level changes.
        """
        target_pct = max(0, min(100, target_pct))
        current = self.brightness

        log.info(f"Smooth transition: {current}% → {target_pct}%")

        # ── Target is OFF — fade down smoothly first ──────────────────
        if target_pct == 0:
            if self.is_on:
                await self.smooth_off()
            return

        # ── Light currently OFF — turn on then smoothly fade to target ─
        if not self.is_on:
            log.info("  Light off → turning on (will fade down to target if needed)")
            await self.turn_on()      # comes on at 100%
            current = 100
            await asyncio.sleep(0.4)

        # ── Already at target ───────────────────────────────────────────
        if abs(target_pct - current) < 3:
            log.info("  Already at target")
            return

        # ── Dim DOWN ───────────────────────────────────────────────────
        if target_pct < current:
            drop_pct = current - target_pct
            duration = (drop_pct / 100.0) * DIM_FULL_TIME_SEC
            log.info(f"  Dim down {drop_pct}% — hold dim for {duration:.2f}s")
            await self._hold_dim(duration)

        # ── Brighten UP ────────────────────────────────────────────────
        else:
            rise_pct = target_pct - current
            duration = (rise_pct / 100.0) * BRIGHTEN_FULL_TIME
            log.info(f"  Brighten {rise_pct}% — hold brighten for {duration:.2f}s")
            await self._hold_brighten(duration)

        self.brightness = target_pct
        log.info(f"  ✓ At {target_pct}%")


# ── Manual test ──────────────────────────────────────────────────────────────
if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s: %(message)s")

    async def test():
        ctrl = DALIController()
        if not await ctrl.connect():
            print("Cannot connect")
            return

        print("\n--- Smooth Bidirectional Dimming Test ---")
        print(" 1. 100% Full bright")
        print(" 2. 75%")
        print(" 3. 50%")
        print(" 4. 25%")
        print(" 5. 0% OFF")
        print(" 6. Custom %")
        print(" q. Quit")

        while True:
            c = input("\nChoice: ").strip().lower()
            if c == "1": await ctrl.go_to_brightness(100)
            elif c == "2": await ctrl.go_to_brightness(75)
            elif c == "3": await ctrl.go_to_brightness(50)
            elif c == "4": await ctrl.go_to_brightness(25)
            elif c == "5": await ctrl.go_to_brightness(0)
            elif c == "6":
                try:
                    p = int(input("  Target %: "))
                    await ctrl.go_to_brightness(p)
                except ValueError: pass
            elif c == "q": break
        await ctrl.disconnect()

    asyncio.run(test())
