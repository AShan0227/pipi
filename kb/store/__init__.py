"""KB 存储后端"""
from kb.store.relational import RelationalStore, get_store
from kb.store.raw import RawArchive

__all__ = ["RelationalStore", "RawArchive", "get_store"]
