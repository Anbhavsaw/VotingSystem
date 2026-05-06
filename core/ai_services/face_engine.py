try:
    import base64
    import cv2
    import numpy as np
    
    # Load pre-trained face cascade classifier (OpenCV)
    face_cascade = cv2.CascadeClassifier(
        cv2.data.haarcascades + 'haarcascade_frontalface_default.xml'
    )
    face_recognition = True
    print("[FACE_ENGINE] ✓ OpenCV, NumPy, and Haar Cascade loaded successfully")
except Exception as e:
    face_recognition = None
    np = None
    face_cascade = None
    print(f"[FACE_ENGINE] ✗ Loading failed: {type(e).__name__}: {e}")


FACE_TEMPLATE_VERSION = 3
FACE_EMBED_SIZE = 200
LBPH_MATCH_THRESHOLD = 85.0


def _read_image(image_input):
    if hasattr(image_input, 'seek'):
        image_input.seek(0)

    if hasattr(image_input, 'read'):
        image_array = np.frombuffer(image_input.read(), dtype=np.uint8)
        return cv2.imdecode(image_array, cv2.IMREAD_COLOR)

    return cv2.imread(str(image_input))


def _detect_faces(gray_image):
    detected_faces = []
    for scale_factor in [1.05, 1.1, 1.15, 1.2]:
        faces = face_cascade.detectMultiScale(
            gray_image,
            scaleFactor=scale_factor,
            minNeighbors=3,
            minSize=(20, 20),
            maxSize=(500, 500),
        )
        detected_faces.extend(faces)

    return detected_faces


def _dedupe_faces(faces):
    unique_faces = []
    for (x1, y1, w1, h1) in faces:
        is_duplicate = False
        for (x2, y2, w2, h2) in unique_faces:
            overlap_x = not (x1 + w1 < x2 or x2 + w2 < x1)
            overlap_y = not (y1 + h1 < y2 or y2 + h2 < y1)
            if overlap_x and overlap_y:
                is_duplicate = True
                break
        if not is_duplicate:
            unique_faces.append((int(x1), int(y1), int(w1), int(h1)))
    return unique_faces


def _extract_face_crop(image_input):
    if not face_recognition or not face_cascade:
        return None

    try:
        image = _read_image(image_input)
        if image is None:
            print("[FACE_ENGINE] Image decode failed - None returned")
            return None

        print(f"[FACE_ENGINE] Image shape: {image.shape}")

        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        gray = cv2.equalizeHist(gray)

        detected_faces = _detect_faces(gray)

        flipped_gray = cv2.flip(gray, 1)
        flipped_faces = _detect_faces(flipped_gray)
        width = gray.shape[1]

        for (x, y, w, h) in flipped_faces:
            mirrored_x = width - (int(x) + int(w))
            detected_faces.append((mirrored_x, int(y), int(w), int(h)))

        if len(detected_faces) == 0:
            print("[FACE_ENGINE] No faces found in image after multi-scale detection")
            return None

        unique_faces = _dedupe_faces(detected_faces)
        face = max(unique_faces, key=lambda f: f[2] * f[3])
        x, y, w, h = face

        print(f"[FACE_ENGINE] Face found: x={x}, y={y}, w={w}, h={h}")

        pad_x = max(8, int(w * 0.18))
        pad_y = max(8, int(h * 0.22))
        start_x = max(0, x - pad_x)
        start_y = max(0, y - pad_y)
        end_x = min(image.shape[1], x + w + pad_x)
        end_y = min(image.shape[0], y + h + pad_y)

        face_crop = gray[start_y:end_y, start_x:end_x]
        if face_crop.size == 0:
            print("[FACE_ENGINE] Face crop failed - empty crop")
            return None

        face_crop = cv2.resize(face_crop, (FACE_EMBED_SIZE, FACE_EMBED_SIZE), interpolation=cv2.INTER_AREA)
        face_crop = cv2.equalizeHist(face_crop)

        success, face_buffer = cv2.imencode('.png', face_crop)
        if not success:
            print("[FACE_ENGINE] Face encoding failed - image encoding error")
            return None

        face_image = base64.b64encode(face_buffer.tobytes()).decode('ascii')

        embedding = face_crop.astype(np.float32) / 255.0
        embedding = embedding.flatten()
        norm = np.linalg.norm(embedding)
        if norm > 0:
            embedding = embedding / norm

        histogram = cv2.calcHist([face_crop], [0], None, [64], [0, 256])
        histogram = cv2.normalize(histogram, None).flatten()

        template = {
            "version": FACE_TEMPLATE_VERSION,
            "face_image": face_image,
            "face_size": FACE_EMBED_SIZE,
            "embedding": [float(value) for value in embedding.tolist()],
            "histogram": [float(value) for value in histogram.tolist()],
            "bbox": [float(x), float(y), float(w), float(h)],
        }

        print(f"[FACE_ENGINE] Template generated: embedding={len(template['embedding'])}, histogram={len(template['histogram'])}")
        return template
    except Exception as e:
        print(f"[FACE_ENGINE] Error extracting landmarks: {type(e).__name__}: {e}")
        return None


def extract_face_landmarks(image_path):
    """
    Extract a face template from an image using OpenCV Haar Cascade.
    Returns a normalized embedding and histogram for recognition.
    """
    return _extract_face_crop(image_path)


def _is_legacy_encoding(value):
    return isinstance(value, list) and len(value) == 5 and all(isinstance(item, (int, float)) for item in value)


def _decode_face_image(face_image_b64):
    if not face_image_b64:
        return None

    try:
        face_bytes = base64.b64decode(face_image_b64)
        face_array = np.frombuffer(face_bytes, dtype=np.uint8)
        image = cv2.imdecode(face_array, cv2.IMREAD_GRAYSCALE)
        if image is None:
            return None
        return cv2.resize(image, (FACE_EMBED_SIZE, FACE_EMBED_SIZE), interpolation=cv2.INTER_AREA)
    except Exception:
        return None


def _template_to_face_image(template):
    if not isinstance(template, dict):
        return None

    if template.get("face_image"):
        return _decode_face_image(template.get("face_image"))

    # Backward compatibility for older dict templates without stored image.
    return None


def _lbph_confidence(stored_face_image, live_face_image):
    if stored_face_image is None or live_face_image is None:
        return None

    if not hasattr(cv2, 'face') or not hasattr(cv2.face, 'LBPHFaceRecognizer_create'):
        return None

    try:
        recognizer = cv2.face.LBPHFaceRecognizer_create()
        recognizer.train([stored_face_image], np.array([0], dtype=np.int32))
        _, confidence = recognizer.predict(live_face_image)
        return float(confidence)
    except Exception as e:
        print(f"[FACE_ENGINE] LBPH confidence failed: {type(e).__name__}: {e}")
        return None


def _cosine_similarity(left, right):
    left = np.array(left, dtype=np.float32).flatten()
    right = np.array(right, dtype=np.float32).flatten()

    if left.size == 0 or right.size == 0 or left.size != right.size:
        return 0.0

    left_norm = np.linalg.norm(left)
    right_norm = np.linalg.norm(right)
    if left_norm == 0 or right_norm == 0:
        return 0.0

    return float(np.dot(left, right) / (left_norm * right_norm))


def _histogram_similarity(left, right):
    left = np.array(left, dtype=np.float32).flatten()
    right = np.array(right, dtype=np.float32).flatten()

    if left.size == 0 or right.size == 0 or left.size != right.size:
        return 0.0

    correlation = cv2.compareHist(left, right, cv2.HISTCMP_CORREL)
    return float((correlation + 1.0) / 2.0)


def _legacy_similarity(stored_encoding_list, live_encoding):
    stored_array = np.array(stored_encoding_list, dtype=np.float32)
    live_array = np.array(live_encoding, dtype=np.float32)

    if stored_array.size != live_array.size:
        return 0.0

    diff = live_array - stored_array
    max_var = np.array([50, 50, 30, 30, 0.3], dtype=np.float32)
    normalized_diff = np.abs(diff) / (max_var + 1e-8)
    similarity = 1.0 - np.mean(normalized_diff)
    return float(max(0.0, min(1.0, similarity)))


def _legacy_encoding_from_template(template):
    bbox = template.get("bbox", []) if isinstance(template, dict) else []
    if len(bbox) != 4:
        return []

    x, y, w, h = bbox
    return [
        float(x + (w / 2.0)),
        float(y + (h / 2.0)),
        float(w),
        float(h),
        float(w / (h + 1.0)),
    ]


def _template_similarity(stored_template, live_template):
    if isinstance(stored_template, dict):
        stored_embedding = stored_template.get("embedding", [])
        stored_histogram = stored_template.get("histogram", [])
    else:
        return 0.0

    live_embedding = live_template.get("embedding", [])
    live_histogram = live_template.get("histogram", [])

    embedding_similarity = _cosine_similarity(stored_embedding, live_embedding)
    histogram_similarity = _histogram_similarity(stored_histogram, live_histogram)

    # Keep the score conservative; the embedding does most of the work.
    score = (0.8 * embedding_similarity) + (0.2 * histogram_similarity)
    return float(max(0.0, min(1.0, score)))


def _stored_template_similarity(stored_template, live_template):
    stored_face_image = _template_to_face_image(stored_template)
    live_face_image = _template_to_face_image(live_template)

    confidence = _lbph_confidence(stored_face_image, live_face_image)
    if confidence is None:
        return None, 0.0

    similarity = max(0.0, min(1.0, 1.0 - (confidence / 100.0)))
    return confidence, similarity


def _combined_template_similarity(stored_template, live_template):
    confidence, lbph_similarity = _stored_template_similarity(stored_template, live_template)
    template_similarity = _template_similarity(stored_template, live_template)

    if confidence is None:
        return None, template_similarity

    combined = (0.65 * lbph_similarity) + (0.35 * template_similarity)
    return confidence, float(max(0.0, min(1.0, combined)))


def verify_face(uploaded_image, stored_encoding_list):
    """
    Compares live face against stored face template using similarity scoring.
    """
    if not face_recognition or not stored_encoding_list:
        return False, 0.0
    
    try:
        live_encoding = extract_face_landmarks(uploaded_image)
        
        if not live_encoding:
            return False, 0.0

        if _is_legacy_encoding(stored_encoding_list):
            similarity = _legacy_similarity(stored_encoding_list, _legacy_encoding_from_template(live_encoding))
            return similarity > 0.65, similarity

        if isinstance(stored_encoding_list, dict) and stored_encoding_list.get("face_image"):
            confidence, similarity = _combined_template_similarity(stored_encoding_list, live_encoding)
            if confidence is None:
                similarity = _template_similarity(stored_encoding_list, live_encoding)
                return similarity >= 0.82, similarity

            is_match = confidence <= LBPH_MATCH_THRESHOLD and similarity >= 0.62
            return is_match, similarity

        similarity = _template_similarity(stored_encoding_list, live_encoding)
        is_match = similarity >= 0.82

        return is_match, similarity
    except Exception as e:
        print(f"Error verifying face: {e}")
        return False, 0.0


def extract_face_encoding(uploaded_image):
    """
    Extracts a normalized face template from an image.
    Returns None if no face is detected.
    """
    if not face_recognition:
        return None
    
    try:
        encoding = extract_face_landmarks(uploaded_image)
        return encoding
    except Exception as e:
        print(f"Error extracting encoding: {e}")
        return None


def check_for_duplicates(live_image, all_voters_queryset):
    """
    Checks if this face is too similar to any existing voter.
    """
    if not face_recognition:
        return False
    
    try:
        live_encoding = extract_face_landmarks(live_image)
        
        if not live_encoding:
            return False
        
        # Check against all voters
        for voter in all_voters_queryset:
            if voter.face_encoding:
                if _is_legacy_encoding(voter.face_encoding):
                    similarity = _legacy_similarity(voter.face_encoding, _legacy_encoding_from_template(live_encoding))
                elif isinstance(voter.face_encoding, dict) and voter.face_encoding.get("face_image"):
                    confidence, similarity = _combined_template_similarity(voter.face_encoding, live_encoding)
                    if confidence is None:
                        similarity = _template_similarity(voter.face_encoding, live_encoding)
                else:
                    similarity = _template_similarity(voter.face_encoding, live_encoding)

                # Stricter threshold for duplicate detection
                if similarity > 0.78:
                    return True  # Duplicate found!
        
        return False
    except Exception as e:
        print(f"Error checking duplicates: {e}")
        return False