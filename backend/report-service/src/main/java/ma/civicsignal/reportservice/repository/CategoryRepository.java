package ma.civicsignal.reportservice.repository;

import ma.civicsignal.reportservice.entity.Category;
import org.springframework.data.jpa.repository.JpaRepository;

public interface CategoryRepository extends JpaRepository<Category, String> {
}
