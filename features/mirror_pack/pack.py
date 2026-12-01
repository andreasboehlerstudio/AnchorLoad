from app.hafen.mirror_task import MirrorTask
from app.models.pack import FeaturePack


class MirrorPack(FeaturePack):
    # Importing MirrorTask registers the persisted types before queue restoration.
    packId = MirrorTask.packId
