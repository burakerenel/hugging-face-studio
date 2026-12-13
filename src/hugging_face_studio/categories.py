"""The task categories of Hugging Face and what this app uses for each of them."""

from .schema import TASKS

# Group -> category -> (Turkish name, tasks of this app). The English name comes from the key.
TREE: dict[str, dict[str, tuple[str, tuple[str, ...]]]] = {
    "multimodal": {
        "Audio-Text-to-Text": ("Sesten metne sohbet", ("speech-recognition", "audio-classification")),
        "Image-Text-to-Text": ("Görsel hakkında sohbet", ("image-text-to-text",)),
        "Image-Text-to-Image": ("Komutla görsel düzenleme", ("image-to-image",)),
        "Image-Text-to-Video": ("Görsel ve metinden video", ("image-to-video", "parallax-video")),
        "Visual Question Answering": ("Görsele soru sor", ("image-text-to-text",)),
        "Document Question Answering": ("Belgeye soru sor", ("image-text-to-text", "question-answering")),
        "Video-Text-to-Text": ("Videoya soru sor", ("image-text-to-text",)),
        "Visual Document Retrieval": ("Sayfalar içinde arama", ("visual-document-retrieval",)),
        "Any-to-Any": ("Her şeyden her şeye", ("text-to-image", "text-to-speech", "add-audio")),
    },
    "vision": {
        "Depth Estimation": ("Derinlik çıkarma", ("depth-estimation",)),
        "Image Classification": ("Görsel sınıflandırma", ("image-classification",)),
        "Object Detection": ("Nesne bulma", ("object-detection",)),
        "Image Segmentation": ("Görseli bölgelere ayırma", ("image-segmentation", "background-removal")),
        "Text-to-Image": ("Metinden görsel", ("text-to-image",)),
        "Image-to-Text": ("Görselden metin", ("image-to-text",)),
        "Image-to-Image": ("Görselden görsel", ("image-to-image", "image-upscale")),
        "Image-to-Video": ("Görselden video", ("image-to-video", "parallax-video", "camera-move")),
        "Unconditional Image Generation": ("Rastgele görsel üretme", ("unconditional-image-generation",)),
        "Video Classification": ("Video sınıflandırma", ("video-classification",)),
        "Text-to-Video": ("Metinden video", ("text-to-video",)),
        "Zero-Shot Image Classification": ("Kendi etiketlerinle görsel", ("zero-shot-image-classification",)),
        "Mask Generation": ("Maske çıkarma", ("mask-generation",)),
        "Zero-Shot Object Detection": ("Adını söylediğini bulma", ("zero-shot-object-detection",)),
        "Text-to-3D": ("Metinden 3B", ("text-to-3d",)),
        "Image-to-3D": ("Görselden 3B", ("image-to-3d", "relief-3d")),
        "Image Feature Extraction": ("Görsel benzerliği", ("image-feature-extraction",)),
        "Keypoint Detection": ("Vücut duruşu", ("keypoint-detection",)),
        "Video-to-Video": ("Videodan video", ("video-to-video",)),
    },
    "language": {
        "Text Classification": ("Metin sınıflandırma", ("text-classification",)),
        "Token Classification": ("İsim ve yer bulma", ("token-classification",)),
        "Table Question Answering": ("Tabloya soru sor", ("table-question-answering",)),
        "Question Answering": ("Metinde cevap bulma", ("question-answering",)),
        "Zero-Shot Classification": ("Kendi etiketlerinle metin", ("zero-shot-classification",)),
        "Translation": ("Çeviri", ("translation", "text-generation")),
        "Summarization": ("Özetleme", ("summarization", "text-generation")),
        "Feature Extraction": ("Anlam haritası", ("feature-extraction",)),
        "Text Generation": ("Metin üretme", ("text-generation",)),
        "Fill-Mask": ("Boşluk doldurma", ("fill-mask",)),
        "Sentence Similarity": ("Anlamca benzerlik", ("sentence-similarity",)),
        "Text Ranking": ("Metin sıralama", ("text-ranking",)),
    },
    "audio": {
        "Text-to-Speech": ("Seslendirme", ("text-to-speech",)),
        "Text-to-Audio": ("Metinden müzik", ("text-to-music",)),
        "Automatic Speech Recognition": ("Konuşmayı yazıya dökme", ("speech-recognition",)),
        "Audio-to-Audio": ("Ses temizleme", ("clean-audio",)),
        "Audio Classification": ("Ses tanıma", ("audio-classification",)),
        "Voice Activity Detection": ("Konuşma anlarını bulma", ("voice-activity-detection",)),
    },
    "tabular": {
        "Tabular Classification": ("Tabloda sınıf tahmini", ("predict-column",)),
        "Tabular Regression": ("Tabloda sayı tahmini", ("predict-column",)),
        "Time Series Forecasting": ("Geleceği tahmin", ("time-series-forecasting",)),
    },
    "other": {
        "Reinforcement Learning": ("Pekiştirmeli öğrenme", ("train-agent",)),
        "Robotics": ("Robotik", ("robot-arm",)),
        "Graph Machine Learning": ("Ağ analizi", ("graph-analysis",)),
    },
}
NAMES = {category: names[0] for group in TREE.values() for category, names in group.items()}
GROUP_OF = {category: group for group, items in TREE.items() for category in items}
GROUPS = tuple(TREE)


def of_tasks(tasks) -> list[str]:
    """Categories touched by a flow, the first task's first."""
    found = []
    for task in tasks:
        for group in (*GROUPS[1:], GROUPS[0]):  # the plain category before the mixed ones
            for category, (_, used) in TREE[group].items():
                if task in used and category not in found and category != "Any-to-Any":
                    found.append(category)
    if len({TASKS[t].output for t in tasks} & {"image", "video", "audio", "model3d"}) >= 3:
        found.append("Any-to-Any")
    return found


assert all(t in TASKS for items in TREE.values() for _, used in items.values() for t in used)
