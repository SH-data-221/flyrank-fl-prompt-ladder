To provide a complete and practical example, I have chosen **Node.js with Express**, as it is one of the most popular and readable backend environments. I will also use **MongoDB (with Mongoose)** to show how form data is saved to a database, and **Joi** for data validation.

This backend handles a standard "Contact Us" or "Registration" form.

### 1. Project Setup
First, make sure you have Node.js installed. Then, initialize a project and install the required packages:

```bash
mkdir form-backend
cd form-backend
npm init -y
npm install express mongoose cors dotenv joi
```

### 2. The Code (`server.js`)

Create a file named `server.js` and paste the following code:

```javascript
require('dotenv').config();
const express = require('express');
const mongoose = require('mongoose');
const cors = require('cors');
const Joi = require('joi');

const app = express();

// --- 1. Middleware ---
app.use(express.json()); // Parses incoming JSON requests
app.use(cors());         // Enables CORS so your frontend can talk to this backend

// --- 2. Database Connection ---
// Replace with your MongoDB connection string (or use MongoDB Atlas)
const MONGODB_URI = process.env.MONGODB_URI || 'mongodb://localhost:27017/form-database';

mongoose.connect(MONGODB_URI)
  .then(() => console.log('Connected to MongoDB'))
  .catch((err) => console.error('MongoDB connection error:', err));

// --- 3. Define Database Schema & Model ---
const formSchema = new mongoose.Schema({
  name: { type: String, required: true },
  email: { type: String, required: true },
  message: { type: String, required: true },
  createdAt: { type: Date, default: Date.now }
});

const FormSubmission = mongoose.model('FormSubmission', formSchema);

// --- 4. Validation Schema (using Joi) ---
const submissionValidationSchema = Joi.object({
  name: Joi.string().min(2).max(50).required(),
  email: Joi.string().email().required(),
  message: Joi.string().min(10).max(500).required()
});

// --- 5. Form Endpoint ---
app.post('/api/submit-form', async (req, res) => {
  try {
    // A. Validate the incoming data against the schema
    const { error, value } = submissionValidationSchema.validate(req.body);
    
    if (error) {
      // If validation fails, send a 400 Bad Request response with the error details
      return res.status(400).json({ 
        success: false, 
        message: 'Validation failed', 
        details: error.details[0].message 
      });
    }

    // B. Create a new document using the validated data
    const newSubmission = new FormSubmission({
      name: value.name,
      email: value.email,
      message: value.message
    });

    // C. Save to the database
    await newSubmission.save();

    // D. Send a success response
    return res.status(201).json({ 
      success: true, 
      message: 'Form submitted successfully!' 
    });

  } catch (err) {
    console.error('Server error:', err);
    return res.status(500).json({ 
      success: false, 
      message: 'Internal server error. Please try again later.' 
    });
  }
});

// --- 6. Start Server ---
const PORT = process.env.PORT || 5000;
app.listen(PORT, () => {
  console.log(`Server is running on http://localhost:${PORT}`);
});
```

---

### How to Test It

You can test this backend using **cURL** in your terminal or via **Postman**:

```bash
curl -X POST http://localhost:5000/api/submit-form \
-H "Content-Type: application/json" \
-d '{"name": "John Doe", "email": "john@example.com", "message": "This is a test message that is long enough."}'
```

### What this code does:
1. **Security & Parsing:** It allows cross-origin requests (CORS) so your HTML/React frontend can reach it, and parses incoming JSON data.
2. **Validation:** It uses `Joi` to ensure the user actually provided a valid email, a proper name, and a message of the correct length *before* hitting the database.
3. **Database Storage:** It saves the sanitized data safely into MongoDB.
4. **Error Handling:** It catches database connection errors or bad inputs and returns appropriate HTTP status codes (`400` for bad input, `500` for server errors).