"""The coach's API key on iOS: the iOS Keychain, nowhere else (AC-01).

Same get / set / delete as the macOS store in app/coach/keystore.py, which the
app uses through its KEYSTORE setting. The Security framework is reached through
a thin adapter, so everything that decides what to do with a status code is
plain Python and tested without a phone.
"""

from app.coach.keystore import ACCOUNT, SERVICE, KeystoreUnavailable, validate_key

# OSStatus values from Security/SecBase.h
SUCCESS = 0
ITEM_NOT_FOUND = -25300
DUPLICATE_ITEM = -25299

# Readable after the phone's first unlock since restart, and never copied to
# iCloud Keychain or a backup: the key belongs to this phone only.
THIS_DEVICE_AFTER_FIRST_UNLOCK = "kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly"


class IOSKeychain:
    available = True

    def __init__(self, security=None):
        # Built on first use: the real adapter only loads on a phone.
        self._security = security

    @property
    def _sec(self):
        if self._security is None:
            self._security = RubiconSecurity()
        return self._security

    def get(self):
        status, data = self._sec.copy(SERVICE, ACCOUNT)
        if status == ITEM_NOT_FOUND:
            return None
        if status != SUCCESS:
            raise KeystoreUnavailable(f"the keychain could not be read ({status})")
        return data.decode("utf-8") or None

    def set(self, key):
        key = validate_key(key)
        # Delete then add: one code path whether or not a key was there before.
        self.delete()
        status = self._sec.add(SERVICE, ACCOUNT, key.encode("utf-8"), THIS_DEVICE_AFTER_FIRST_UNLOCK)
        if status != SUCCESS:
            raise KeystoreUnavailable(f"the keychain did not keep the key ({status})")

    def delete(self):
        status = self._sec.delete(SERVICE, ACCOUNT)
        if status not in (SUCCESS, ITEM_NOT_FOUND):
            raise KeystoreUnavailable(f"the keychain could not be changed ({status})")


class RubiconSecurity:
    """SecItemCopyMatching / SecItemAdd / SecItemDelete through rubicon-objc.

    Only runs inside the phone app; checked by eye on the iOS simulator.
    """

    def __init__(self):
        from ctypes import POINTER, byref, c_int32, string_at

        from rubicon.objc import ObjCClass, ObjCInstance, objc_const
        from rubicon.objc.runtime import load_library, objc_id

        self._lib = load_library("Security")
        for name in ("SecItemCopyMatching", "SecItemAdd"):
            fn = getattr(self._lib, name)
            fn.argtypes = [objc_id, POINTER(objc_id)]
            fn.restype = c_int32
        self._lib.SecItemDelete.argtypes = [objc_id]
        self._lib.SecItemDelete.restype = c_int32

        self._const = lambda name: objc_const(self._lib, name)
        self._dict = ObjCClass("NSMutableDictionary")
        self._string = ObjCClass("NSString")
        self._data = ObjCClass("NSData")
        self._number = ObjCClass("NSNumber")
        self._instance = ObjCInstance
        self._byref = byref
        self._string_at = string_at
        self._objc_id = objc_id

    def _query(self, service, account, **extra):
        # An NSMutableDictionary built in place: the Security constants are
        # Objective-C strings, which can't be Python dict keys.
        query = self._dict.dictionary()
        query.setObject(self._const("kSecClassGenericPassword"), forKey=self._const("kSecClass"))
        query.setObject(self._string.stringWithString(service), forKey=self._const("kSecAttrService"))
        query.setObject(self._string.stringWithString(account), forKey=self._const("kSecAttrAccount"))
        for name, value in extra.items():
            query.setObject(value, forKey=self._const(name))
        return query

    def copy(self, service, account):
        query = self._query(
            service, account,
            kSecReturnData=self._number.numberWithBool(True),
            kSecMatchLimit=self._const("kSecMatchLimitOne"),
        )
        result = self._objc_id()
        status = self._lib.SecItemCopyMatching(query, self._byref(result))
        if status != SUCCESS or not result:
            return status, None
        data = self._instance(result)
        return status, self._string_at(data.bytes, data.length)

    def add(self, service, account, data, accessible):
        query = self._query(
            service, account,
            kSecValueData=self._data.dataWithBytes(data, length=len(data)),
            kSecAttrAccessible=self._const(accessible),
        )
        return self._lib.SecItemAdd(query, None)

    def delete(self, service, account):
        return self._lib.SecItemDelete(self._query(service, account))
