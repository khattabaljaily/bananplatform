from django.apps import AppConfig


class CreditsConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'apps.credits'
    verbose_name = 'Credits'

    def ready(self):
        from django.db.models.signals import post_save, post_migrate
        from django.contrib.auth import get_user_model
        from django.dispatch import receiver

        User = get_user_model()

        # weak=False: these handlers are local functions, so with Django's default weak reference
        # they were garbage-collected as soon as ready() returned and never ran.
        @receiver(post_save, sender=User, weak=False, dispatch_uid='credits.create_user_credits')
        def create_user_credits(sender, instance, created, **kwargs):
            if created:
                from .models import UserCredits, PointsConfig, PointsTransaction
                config = PointsConfig.get()
                credits, was_new = UserCredits.objects.get_or_create(user=instance)
                if was_new and config.new_user_gift > 0:
                    credits.balance = config.new_user_gift
                    credits.save(update_fields=['balance'])
                    PointsTransaction.objects.create(
                        user=instance,
                        delta=config.new_user_gift,
                        action=PointsTransaction.ACTION_GIFT,
                        description='Welcome gift',
                    )

        @receiver(post_migrate, weak=False, dispatch_uid='credits.populate_service_costs')
        def populate_service_costs(sender, **kwargs):
            if sender.name != 'apps.credits':
                return
            try:
                from .models import ServiceCost, SERVICE_COST_DEFAULTS
                for key, (name, cost) in SERVICE_COST_DEFAULTS.items():
                    ServiceCost.objects.get_or_create(
                        service_key=key,
                        defaults={'service_name': name, 'base_cost': cost},
                    )
            except Exception:
                pass
