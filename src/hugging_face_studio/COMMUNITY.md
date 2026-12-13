# Community flows

Flows picked by the community. Hugging Face Studio reads this file directly from GitHub; there is no server behind it.
**Higher in the file means higher in the app.**

To add yours: press *Share* on a flow in the app. It copies the entry and opens this file in GitHub's editor. Paste
it at the end and propose the change. Maintainers review the pull request, and may move popular flows up.

Rules: one `##` heading per flow, a unique `id`, only tasks the app knows, no personal data, nothing that imitates a
real person without consent.

## Trailer for my product

- id: product-trailer
- by: Studio
- needs: image
- tasks: background-removal, text-to-image, place-on-background, camera-move, text-to-speech, text-to-music, add-audio
- title-tr: Ürünüm için fragman
- about-tr: Tek ürün fotoğrafından müzikli, seslendirmeli kısa reklam
- art: a sneaker on a podium with spotlights and smoke

A short ad with music and voice-over from one product photo

```prompt
Cut out the product in this photo, place it in a dramatic studio scene, add a slow camera move of 10 seconds, write
and speak a punchy two sentence voice-over and put energetic music quietly underneath.
```

```prompt-tr
Bu fotoğraftaki ürünü kes, etkileyici bir stüdyo sahnesine yerleştir, 10 saniyelik yavaş bir kamera hareketi ver, iki
cümlelik vurucu bir seslendirme yaz ve oku, altına kısık sesle enerjik bir müzik koy.
```

## Random photo to 3D

- id: random-3d
- by: Studio
- tasks: dataset-sample, background-removal, depth-estimation, relief-3d
- title-tr: Rastgele fotoğraftan 3B
- about-tr: Bir hayvan fotoğrafı bulur, arka planını siler, 3B yapar
- art: a small corgi figurine on a turntable

Finds an animal photo, removes the background, makes it 3D

```prompt
Fetch a random cat or dog photo from the data set, remove its background, then turn only the animal into a detailed 3D
relief.
```

```prompt-tr
Veri setinden rastgele bir kedi veya köpek fotoğrafı bul, arka planını temizle, sonra yalnızca hayvanı ayrıntılı bir 3B
kabartmaya çevir.
```

## Meeting in one page

- id: meeting-page
- by: Studio
- needs: audio
- tasks: voice-activity-detection, keep-speech, speech-recognition
- title-tr: Tek sayfada toplantı
- about-tr: Sessizlikleri keser, yazıya döker, kararları ve görevleri çıkarır
- art: a meeting table seen from above with paper notes

Cuts the silence, transcribes, lists decisions and tasks

```prompt
Find where people speak in this recording, cut out the silence, transcribe it, and give me one page: summary, decisions,
tasks with owners, open questions.
```

```prompt-tr
Bu kayıtta konuşulan yerleri bul, sessizlikleri kes, yazıya dök ve bana tek sayfa ver: özet, kararlar, sorumlusuyla
görevler, açık sorular.
```

## Food menu with pictures

- id: food-menu
- by: Studio
- tasks: text-to-image, text-to-image, text-to-image, add-text, join-videos, camera-move
- title-tr: Görselli menü videosu
- about-tr: Üç yemek çizer, adlarını yazar, kısa bir menü videosu yapar
- art: three gourmet dishes on a dark wooden table

Draws three dishes, writes their names, makes a menu clip

```prompt
Draw three appetizing dishes of an Aegean restaurant, write the name of each dish on its picture, give each a 3 second
camera move and join them into one menu video.
```

```prompt-tr
Ege mutfağından üç iştah açıcı yemek çiz, her görselin üzerine yemeğin adını yaz, her birine 3 saniyelik kamera hareketi
ver ve hepsini tek bir menü videosunda birleştir.
```
