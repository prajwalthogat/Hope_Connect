from flask_wtf import FlaskForm
from wtforms import (
    StringField,
    SelectField,
    FloatField,
    IntegerField,
    TextAreaField,
    MultipleFileField,
)
from wtforms.validators import DataRequired, Length, Optional, NumberRange

CATEGORY_CHOICES = [
    ("Food", "Food"),
    ("Clothes", "Clothes"),
    ("Essentials", "Essentials"),
    ("Celebration", "Celebration Donations"),
]

DIETARY_CHOICES = [
    ("Veg", "Vegetarian"),
    ("Non-Veg", "Non-Vegetarian"),
    ("Vegan", "Vegan"),
    ("Mixed", "Mixed"),
    ("N/A", "Not Applicable"),
]


class DonationForm(FlaskForm):
    category = SelectField("Donation Category", choices=CATEGORY_CHOICES, validators=[DataRequired()])
    title = StringField("Item / Food / Event Title", validators=[DataRequired(), Length(min=3, max=200)])
    description = TextAreaField("Detailed Description", validators=[Optional(), Length(max=2000)])

    quantity_value = FloatField("Quantity", validators=[DataRequired(), NumberRange(min=0.1, max=100000)])
    quantity_unit = StringField("Unit (portions, kg, sets, boxes)", default="portions", validators=[DataRequired(), Length(max=40)])
    estimated_portions = IntegerField("Estimated People Served / Portions", default=10, validators=[Optional(), NumberRange(min=0, max=100000)])

    # Food fields
    food_category = StringField("Food Category (e.g., Cooked Meals, Bakery, Produce)", validators=[Optional(), Length(max=80)])
    dietary_type = SelectField("Dietary Type", choices=DIETARY_CHOICES, default="Veg", validators=[Optional()])
    prepared_at = StringField("Preparation Date & Time", validators=[Optional(), Length(max=40)])
    expires_at = StringField("Expiry / Collection Deadline", validators=[Optional(), Length(max=40)])
    storage_conditions = StringField("Storage Conditions (Hot Box, Refrigerated, Room Temp)", validators=[Optional(), Length(max=160)])
    storage_temperature = StringField("Storage Temperature (Optional)", validators=[Optional(), Length(max=60)])

    # Clothes & Essentials fields
    clothing_type = StringField("Clothing Type / Item Category", validators=[Optional(), Length(max=80)])
    clothing_size = StringField("Size (e.g., Kids, S/M/L, Mixed)", validators=[Optional(), Length(max=50)])
    item_condition = SelectField(
        "Condition",
        choices=[("", "Select condition"), ("New", "New"), ("Gently Used", "Gently Used"), ("Clean & Reusable", "Clean & Reusable")],
        validators=[Optional()],
    )

    # Celebration fields
    event_name = StringField("Event / Celebration Name", validators=[Optional(), Length(max=160)])
    event_type = StringField("Event Type (Wedding, Birthday, Festival, Corporate)", validators=[Optional(), Length(max=80)])

    # Location fields
    pickup_address = StringField("Pickup Address", validators=[DataRequired(), Length(min=5, max=350)])
    city = StringField("City", default="Mysuru", validators=[DataRequired(), Length(max=80)])
    locality = StringField("Mysuru Locality", validators=[DataRequired(), Length(min=2, max=120)])
    pincode = StringField("Pincode", validators=[DataRequired(), Length(min=6, max=10)])
    latitude = FloatField("Latitude", validators=[Optional()])
    longitude = FloatField("Longitude", validators=[Optional()])

    images = MultipleFileField("Upload Photos (Multiple Allowed)")


class ComplaintForm(FlaskForm):
    subject = StringField("Subject", validators=[DataRequired(), Length(min=3, max=180)])
    category = SelectField(
        "Category",
        choices=[
            ("General", "General"),
            ("Food Quality", "Food Quality / Safety"),
            ("Pickup Delay", "Pickup / Delivery Issue"),
            ("Account Verification", "Account Verification"),
            ("Technical", "Technical Support"),
        ],
        validators=[DataRequired()],
    )
    donation_id = IntegerField("Related Donation ID (Optional)", validators=[Optional()])
    description = TextAreaField("Details", validators=[DataRequired(), Length(min=10, max=2000)])


class ReviewForm(FlaskForm):
    rating = SelectField(
        "Rating",
        choices=[("5", "5 - Excellent"), ("4", "4 - Very Good"), ("3", "3 - Good"), ("2", "2 - Fair"), ("1", "1 - Needs Improvement")],
        validators=[DataRequired()],
    )
    donation_id = IntegerField("Donation ID (Optional)", validators=[Optional()])
    comment = TextAreaField("Your Experience with HopeConnect Mysuru", validators=[DataRequired(), Length(min=8, max=1200)])
