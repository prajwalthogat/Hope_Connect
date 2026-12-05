from flask_wtf import FlaskForm
from flask_wtf.file import FileField, FileAllowed
from wtforms import (
    StringField,
    PasswordField,
    SelectField,
    IntegerField,
    FloatField,
    TextAreaField,
    BooleanField,
)
from wtforms.validators import DataRequired, Email, Length, EqualTo, Optional, NumberRange


DONOR_TYPE_CHOICES = [
    ("Individual", "Individual"),
    ("Restaurant", "Restaurant"),
    ("Hotel", "Hotel"),
    ("Supermarket", "Supermarket"),
    ("Grocery Store", "Grocery Store"),
    ("Marriage Hall", "Marriage Hall"),
    ("Event Organizer", "Event Organizer"),
    ("Corporate Organization", "Corporate Organization"),
    ("Other Business", "Other Business"),
]

RECEIVER_TYPE_CHOICES = [
    ("NGO", "NGO"),
    ("Charitable Trust", "Charitable Trust"),
    ("Orphanage", "Orphanage"),
    ("Old-Age Home", "Old-Age Home"),
    ("Community Organization", "Community Organization"),
    ("Shelter", "Shelter"),
    ("Other Eligible Organization", "Other Eligible Organization"),
]


class LoginForm(FlaskForm):
    email = StringField("Email Address", validators=[DataRequired(), Email(), Length(max=180)])
    password = PasswordField("Password", validators=[DataRequired(), Length(min=6, max=128)])
    remember_me = BooleanField("Keep me signed in")


class DonorRegisterForm(FlaskForm):
    full_name = StringField("Full Name", validators=[DataRequired(), Length(min=2, max=150)])
    donor_type = SelectField("Account Type", choices=DONOR_TYPE_CHOICES, validators=[DataRequired()])
    business_name = StringField("Business / Organization Name (Optional)", validators=[Optional(), Length(max=180)])
    email = StringField("Email Address", validators=[DataRequired(), Email(), Length(max=180)])
    phone = StringField("Phone Number (+91)", validators=[DataRequired(), Length(min=10, max=20)])
    address = StringField("Pickup Street Address", validators=[DataRequired(), Length(min=5, max=300)])
    city = StringField("City", default="Mysuru", validators=[DataRequired(), Length(max=80)])
    locality = StringField("Mysuru Locality", validators=[DataRequired(), Length(min=2, max=120)])
    pincode = StringField("Pincode", validators=[DataRequired(), Length(min=6, max=10)])
    latitude = FloatField("Latitude", validators=[Optional()])
    longitude = FloatField("Longitude", validators=[Optional()])
    password = PasswordField("Password", validators=[DataRequired(), Length(min=8, max=128)])
    confirm_password = PasswordField(
        "Confirm Password",
        validators=[DataRequired(), EqualTo("password", message="Passwords must match.")],
    )


class ReceiverRegisterForm(FlaskForm):
    organization_name = StringField("Trust / Organization Name", validators=[DataRequired(), Length(min=2, max=200)])
    organization_type = SelectField("Organization Category", choices=RECEIVER_TYPE_CHOICES, validators=[DataRequired()])
    admin_officer_name = StringField("Admin Officer Name", validators=[DataRequired(), Length(min=2, max=150)])
    email = StringField("Official Email Address", validators=[DataRequired(), Email(), Length(max=180)])
    contact_number = StringField("Mobile Number (+91)", validators=[DataRequired(), Length(min=10, max=20)])
    telephone_number = StringField("Office Telephone (Optional)", validators=[Optional(), Length(max=20)])
    full_address = StringField("Full Street Address", validators=[DataRequired(), Length(min=5, max=350)])
    city = StringField("City", default="Mysuru", validators=[DataRequired(), Length(max=80)])
    locality = StringField("Mysuru Locality", validators=[DataRequired(), Length(min=2, max=120)])
    pincode = StringField("Pincode", validators=[DataRequired(), Length(min=6, max=10)])
    people_served = IntegerField("Number of People Served", validators=[DataRequired(), NumberRange(min=1, max=100000)])
    description = TextAreaField("Organization Description & Mission", validators=[DataRequired(), Length(min=10, max=2000)])
    preferred_categories = StringField("Preferred Categories", default="Food,Clothes,Essentials,Celebration")
    latitude = FloatField("Latitude", validators=[Optional()])
    longitude = FloatField("Longitude", validators=[Optional()])
    registration_doc = FileField(
        "Registration Certificate (PDF/Image)",
        validators=[Optional(), FileAllowed(["pdf", "png", "jpg", "jpeg"], "Only PDF or images allowed.")],
    )
    organization_logo = FileField(
        "Organization Logo (Optional)",
        validators=[Optional(), FileAllowed(["png", "jpg", "jpeg", "webp"], "Only images allowed.")],
    )
    password = PasswordField("Password", validators=[DataRequired(), Length(min=8, max=128)])
    confirm_password = PasswordField(
        "Confirm Password",
        validators=[DataRequired(), EqualTo("password", message="Passwords must match.")],
    )


class VolunteerRegisterForm(FlaskForm):
    full_name = StringField("Full Name", validators=[DataRequired(), Length(min=2, max=150)])
    email = StringField("Email Address", validators=[DataRequired(), Email(), Length(max=180)])
    phone = StringField("Phone Number (+91)", validators=[DataRequired(), Length(min=10, max=20)])
    city = StringField("City", default="Mysuru", validators=[DataRequired(), Length(max=80)])
    locality = StringField("Mysuru Locality", validators=[DataRequired(), Length(min=2, max=120)])
    address = StringField("Address (Optional)", validators=[Optional(), Length(max=300)])
    pincode = StringField("Pincode", validators=[Optional(), Length(max=10)])
    vehicle_type = SelectField(
        "Transport Mode",
        choices=[("Two-Wheeler", "Two-Wheeler"), ("Car", "Car"), ("Van / Auto", "Van / Auto"), ("On Foot / Cycle", "On Foot / Cycle")],
        validators=[DataRequired()],
    )
    service_radius_km = FloatField("Service Radius (km)", default=10.0, validators=[DataRequired(), NumberRange(min=1, max=100)])
    latitude = FloatField("Latitude", validators=[Optional()])
    longitude = FloatField("Longitude", validators=[Optional()])
    password = PasswordField("Password", validators=[DataRequired(), Length(min=8, max=128)])
    confirm_password = PasswordField(
        "Confirm Password",
        validators=[DataRequired(), EqualTo("password", message="Passwords must match.")],
    )


class ForgotPasswordForm(FlaskForm):
    email = StringField("Registered Email Address", validators=[DataRequired(), Email(), Length(max=180)])


class ResetPasswordForm(FlaskForm):
    password = PasswordField("New Password", validators=[DataRequired(), Length(min=8, max=128)])
    confirm_password = PasswordField(
        "Confirm New Password",
        validators=[DataRequired(), EqualTo("password", message="Passwords must match.")],
    )
