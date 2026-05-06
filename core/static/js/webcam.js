// const video = document.getElementById('video');
// const canvas = document.getElementById('canvas');
// const captureBtn = document.getElementById('capture-btn');

// // 1. Start the camera
// navigator.mediaDevices.getUserMedia({ video: true })
//     .then(stream => { video.srcObject = stream; });

// // 2. Capture and Send
// captureBtn.addEventListener('click', () => {
//     const context = canvas.getContext('2d');
//     context.drawImage(video, 0, 0, canvas.width, canvas.height);
    
//     const imageData = canvas.toDataURL('image/jpeg');

//     fetch('/verify-face-endpoint/', {
//         method: 'POST',
//         headers: {
//             'X-CSRFToken': getCookie('csrftoken'), // Django protection
//             'Content-Type': 'application/json'
//         },
//         body: JSON.stringify({ image: imageData })
//     })
//     .then(res => res.json())
//     .then(data => {
//         if(data.status === 'success') {
//             window.location.href = "/otp-page/";
//         } else {
//             alert("AI Error: " + data.message);
//         }
//     });
// });

// // Helper function to get Django CSRF cookie
// function getCookie(name) {
//     let cookieValue = null;
//     if (document.cookie && document.cookie !== '') {
//         const cookies = document.cookie.split(';');
//         for (let i = 0; i < cookies.length; i++) {
//             const cookie = cookies[i].trim();
//             if (cookie.substring(0, name.length + 1) === (name + '=')) {
//                 cookieValue = decodeURIComponent(cookie.substring(name.length + 1));
//                 break;
//             }
//         }
//     }
//     return cookieValue;
// }


const video = document.getElementById('video');
const canvas = document.getElementById('canvas');
const captureBtn = document.getElementById('capture-btn');

let streamStarted = false;

// 1. Start camera properly
async function startCamera() {
    const devices = await navigator.mediaDevices.enumerateDevices();

    const droidCam = devices.find(device =>
        device.label.toLowerCase().includes('droidcam')
    );

    const stream = await navigator.mediaDevices.getUserMedia({
        video: {
            deviceId: droidCam ? { exact: droidCam.deviceId } : undefined,
            width: { ideal: 1280 },
            height: { ideal: 720 }
        }
    });

    video.srcObject = stream;

    video.onloadeddata = () => {
        console.log("DroidCam ready");
        canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;

    console.log("Video size:", video.videoWidth, video.videoHeight);
        startAutoCapture();
    };
}

startCamera();


// 2. Capture function (reuse)
function captureImage() {
    const context = canvas.getContext('2d');
    context.drawImage(video, 0, 0, canvas.width, canvas.height);

    const imageData = canvas.toDataURL('image/jpeg');

    fetch('/verify-face-endpoint/', {
        method: 'POST',
        headers: {
            'X-CSRFToken': getCookie('csrftoken'),
            'Content-Type': 'application/json'
        },
        body: JSON.stringify({ image: imageData })
    })
    .then(res => res.json())
    .then(data => {
        if (data.status === 'success') {
            window.location.href = "/otp-page/";
        } else {
            console.log("Face not verified:", data.message);
        }
    });
}


// 3. AUTO CAPTURE LOOP (simple & stable)
let capturing = false;

function startAutoCapture() {
    setInterval(() => {
        if (video.readyState !== 4 || capturing) return;

        capturing = true;

        const context = canvas.getContext('2d');
        context.drawImage(video, 0, 0, canvas.width, canvas.height);

        const imageData = canvas.toDataURL('image/jpeg');

        fetch('/verify-face-endpoint/', {
            method: 'POST',
            headers: {
                'X-CSRFToken': getCookie('csrftoken'),
                'Content-Type': 'application/json'
            },
            body: JSON.stringify({ image: imageData })
        })
        .then(res => res.json())
        .then(data => {
            if (data.status === 'success') {
                window.location.href = "/otp-page/";
            } else {
                capturing = false; // retry if failed
            }
        })
        .catch(() => capturing = false);

    }, 3000); // every 3 sec
}

// 4. Manual button still works
captureBtn.addEventListener('click', captureImage);


// 5. CSRF helper (same)
function getCookie(name) {
    let cookieValue = null;
    if (document.cookie && document.cookie !== '') {
        const cookies = document.cookie.split(';');
        for (let i = 0; i < cookies.length; i++) {
            const cookie = cookies[i].trim();
            if (cookie.substring(0, name.length + 1) === (name + '=')) {
                cookieValue = decodeURIComponent(cookie.substring(name.length + 1));
                break;
            }
        }
    }
    return cookieValue;
}