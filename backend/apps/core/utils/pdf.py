import logging
try:
    from weasyprint import HTML, CSS
except ImportError:
    HTML = None
    CSS = None

from django.template.loader import render_to_string
from django.conf import settings
from django.core.files.base import ContentFile
import uuid

logger = logging.getLogger(__name__)

class PDFUnavailable(Exception):
    """WeasyPrint n'est pas installé sur cette instance.

    Distinct d'un échec de rendu : le serveur fonctionne, c'est la capacité PDF
    qui manque. Les vues doivent répondre 503 (service indisponible) et non 500
    — un 500 laisse croire à un bug alors qu'il suffit d'installer la
    dépendance. WeasyPrint est volontairement absent de certaines images
    (Celery) pour les alléger.
    """


class PDFGenerator:
    """Utility class for generating PDFs"""

    @staticmethod
    def is_available():
        """La génération PDF est-elle possible sur cette instance ?"""
        return HTML is not None

    @staticmethod
    def unavailable_message():
        return ("Génération PDF indisponible : WeasyPrint n'est pas installé "
                "sur cette instance.")
    
    @staticmethod
    def generate(template_name, context, css_files=None, filename=None):
        """
        Generate PDF from Django template
        
        Args:
            template_name (str): Path to Django template
            context (dict): Context data for template
            css_files (list): List of CSS file paths
            filename (str): Output filename (optional)
            
        Returns:
            bytes: PDF content if HTML is found
        """
        if not HTML:
            logger.error("WeasyPrint not installed or dependencies missing")
            return None
            
        try:
            # Render HTML
            html_string = render_to_string(template_name, context)
            
            # Base URL for static files
            base_url = settings.STATIC_ROOT if settings.STATIC_ROOT else settings.BASE_DIR
            
            # Prepare CSS
            stylesheets = []
            if css_files:
                for css in css_files:
                    stylesheets.append(CSS(css))
            
            # Generate PDF
            pdf_file = HTML(string=html_string, base_url=str(base_url)).write_pdf(
                stylesheets=stylesheets,
                presentational_hints=True
            )
            
            return pdf_file
            
        except Exception as e:
            import traceback
            logger.error(f"Error generating PDF: {str(e)}\n{traceback.format_exc()}")
            return None
