
import asyncio
from bluez_peripheral.advert import Advertisement, AdvertisingIncludes
from bluez_peripheral.agent import NoIoAgent
from bluez_peripheral.util import Adapter, get_message_bus
from dbus_next.service import dbus_property
from dbus_next.constants import PropertyAccess
MEM="5c8e7a00-9b21-4c3e-9a10-9d6f5b3a0000"; SVC="5c8e7a00-9b21-4c3e-9a10-9d6f5b3a0005"
class Adv(Advertisement):
    _t=0
    @dbus_property(PropertyAccess.READWRITE)
    def TxPower(self)->"n": return self._t
    @TxPower.setter
    def TxPower(self,v:"n"): self._t=v
async def main():
    bus=await get_message_bus()
    ag=NoIoAgent(); await ag.register(bus)
    ad=await Adapter.get_first(bus); await ad.set_powered(True)
    try: print("SupportedIncludes:", await Advertisement.GetSupportedIncludes(ad))
    except Exception as e: print("GetSupportedIncludes err:", repr(e))
    a=Adv("ar_radar",[MEM,SVC],0x0000,0,includes=AdvertisingIncludes.NONE)
    try:
        await a.register(bus, ad)
        print("[NONE+RWprop] REGISTER OK")
        await asyncio.sleep(2)
    except Exception as e:
        print("[NONE+RWprop] FAIL:", type(e).__name__, e)
asyncio.run(main())
