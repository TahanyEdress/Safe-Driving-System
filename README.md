 🚗 Safe Driving – Drowsy Driver Detection System

An AI-based intelligent system designed to detect driver drowsiness in real-time using face landmarks and deep learning techniques.  
The system is deployed on Raspberry Pi and integrated into a physical hardware prototype car.

---
📌 Project Overview

Driver drowsiness is one of the leading causes of road accidents.  
This project aims to detect eye closure and signs of fatigue using a deep learning model and alert the driver instantly.

The system consists of:
- AI Model for eye state detection
- Raspberry Pi for edge inference
- Camera module for real-time monitoring
- Mobile application for status display and emergency notifications
- Docker-based deployment for portability

---

🚗 Hardware Implementation

![Hardware Prototype](docs/hardware.jpg)

This is the physical prototype car integrating:

- Raspberry Pi 4
- Pi Camera Module
- Buzzer Alert System
- Power Supply Module

The AI model runs directly on the Raspberry Pi for real-time inference.

---

🧠 AI Model

- Model Type: CNN with Transfer Learning
- Framework: TensorFlow / TensorFlow Lite
- Task: Eye State Classification (Open / Closed)
- Deployment Format: .tflite
- Accuracy (Before Deployment): 89%

The optimized TensorFlow Lite model ensures lightweight execution on edge devices.

---

📱 Mobile Application

The mobile application enhances the safety system by:

- Automatically notifying the driver’s nearest or pre-configured emergency contacts in case of severe drowsiness

In critical drowsiness scenarios, automated alerts are sent to the driver’s emergency contacts to ensure immediate assistance and improve safety.

---

 🐳 Deployment

The system is containerized using Docker to ensure:
- Environment consistency
- Dependency management
- Easy portability
